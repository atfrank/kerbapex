# Listens for the engineer's name with Windows' own offline speech recogniser. Started by ears.py; nothing leaves the PC here.
# Everything heard is matched in memory and forgotten, except the question that follows the name: that is written to a WAV.
# Says on stdout, one per line: "@@ready", "@@wake" (the name alone), "@@ask <wav>" (the name and a question),
# "@@said <wav>" (the question after the name alone), "@@near <how sure>" (perhaps the name, not sure
# enough), "@@maybe <wav>|<words>" (a question after a learned spelling of the name: checked before it is answered), "@@talk <seconds> s|<words>"
# (other talk; ears.py keeps the words in memory for a few seconds to learn how the name is misheard, and never writes them down), "@@error <why>".
param([string]$ffmpeg, [string]$source, [string]$names, [string]$outdir, [double]$confidence = 0.55, [double]$armed = 8, [int]$parent = 0,
      [string]$filter = 'anull', [string]$like = '(?!)', [string]$learned = '(?!)', [switch]$trace)      # -trace: also say every word heard (for tests on recordings)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
try {
Add-Type -ReferencedAssemblies System.Speech -TypeDefinition @'
using System;
using System.Diagnostics;
using System.IO;
using System.Speech.AudioFormat;
using System.Speech.Recognition;
using System.Threading;

// ffmpeg's output as the endless, unseekable stream the recogniser reads: a read waits until it is filled
public class MicStream : Stream {
    readonly Stream s;
    public volatile bool Ended;
    public MicStream(Stream s) { this.s = s; }
    public override int Read(byte[] b, int o, int n) {
        int got = 0;
        while (got < n) {
            int k = s.Read(b, o + got, n - got);
            if (k <= 0) { Ended = true; break; }
            got += k;
        }
        return got;
    }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return false; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return -1L; } }
    public override long Position { get { return 0L; } set { } }
    public override long Seek(long o, SeekOrigin w) { return 0L; }
    public override void SetLength(long v) { }
    public override void Write(byte[] b, int o, int n) { }
    public override void Flush() { }
}

public static class Ears {
    static DateTime until = DateTime.MinValue;   // after the bare name, what is said before this moment is the question
    static bool question;                        // the speech going on now began in that time
    static double confidence, armedFor;
    static string dir;
    static System.Text.RegularExpressions.Regex like;  // how dictation tends to write the greeting and the name
    static System.Text.RegularExpressions.Regex learned;  // how it wrote them for this driver
    static bool trace;
    static int n;

    static void Say(string line) { lock (typeof(Ears)) { Console.Out.WriteLine("@@" + line); Console.Out.Flush(); } }

    static void Ask(RecognitionResult r, string kind) {
        until = DateTime.MinValue; question = false;
        Directory.CreateDirectory(dir);              // the reader removes it with the clip
        string p = Path.Combine(dir, "ask" + (++n) + ".wav");
        using (FileStream f = File.Create(p)) r.Audio.WriteToWaveStream(f);
        Say(kind + " " + p + (kind == "maybe" ? "|" + r.Text : ""));
    }

    static void Heard(RecognitionResult r, bool rejected) {
        bool q = question; question = false;
        if (r == null || r.Audio == null) return;
        string g = rejected || r.Grammar == null ? "" : r.Grammar.Name;
        if (trace) Say("trace " + g + " " + r.Confidence.ToString("0.00") + " " + r.Text);
        double sure = r.Confidence;
        if (g == "other" || g == "") {                     // written down as plain talk: is it the name after all?
            System.Text.RegularExpressions.Match m = like.Match(r.Text);
            if (m.Success) { g = r.Text.Length - m.Length > 3 ? "ask" : "wake"; sure = Math.Max(sure, confidence); }
            else if ((m = learned.Match(r.Text)).Success) {
                if (r.Text.Length - m.Length > 3) { Ask(r, "maybe"); return; }
                g = "wake"; sure = Math.Max(sure, confidence);
            }
        }
        if ((g == "ask" || g == "wake") && sure >= confidence) {
            if (g == "ask") { Ask(r, "ask"); return; }
            until = DateTime.UtcNow.AddSeconds(armedFor);
            Say("wake");
        } else if (!q && (g == "ask" || g == "wake")) {
            Say("near " + r.Confidence.ToString("0.00", System.Globalization.CultureInfo.InvariantCulture));
        } else if (!q) {                                   // other talk: only that there was some, to see that the microphone works
            Say("talk " + r.Audio.Duration.TotalSeconds.ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " s|" + r.Text);
        } else if (q && r.Audio.Duration.TotalSeconds >= 0.5) Ask(r, "said");       // a cough is not a question
    }

    public static void Run(string ffmpeg, string source, string names, string outdir, double conf, double armed, int parent, string filter, string pattern, string learnedPattern, bool tr) {
        confidence = conf; armedFor = armed; dir = outdir; trace = tr;
        like = new System.Text.RegularExpressions.Regex(pattern, System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        learned = new System.Text.RegularExpressions.Regex(learnedPattern, System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        ProcessStartInfo i = new ProcessStartInfo(ffmpeg, "-nostdin -loglevel error " + source + " -af " + filter + " -ac 1 -ar 16000 -f s16le -");
        i.UseShellExecute = false; i.RedirectStandardOutput = true; i.CreateNoWindow = true;
        Process mic = Process.Start(i);
        try {
            System.Globalization.CultureInfo en = null;
            foreach (RecognizerInfo ri in SpeechRecognitionEngine.InstalledRecognizers())
                if (ri.Culture.TwoLetterISOLanguageName == "en") { en = ri.Culture; break; }
            if (en == null) { Say("error Windows has no English speech recogniser (Settings > Time & language > Speech)"); return; }
            using (SpeechRecognitionEngine e = new SpeechRecognitionEngine(en)) {
                Choices c = new Choices(names.Split('|'));
                GrammarBuilder a = new GrammarBuilder(); a.Culture = en; a.Append(c);
                GrammarBuilder b = new GrammarBuilder(); b.Culture = en; b.Append(c); b.AppendDictation();
                Grammar wake = new Grammar(a); wake.Name = "wake"; e.LoadGrammar(wake);
                Grammar ask = new Grammar(b); ask.Name = "ask"; e.LoadGrammar(ask);
                DictationGrammar other = new DictationGrammar(); other.Name = "other"; e.LoadGrammar(other);   // takes all other talk
                e.EndSilenceTimeout = TimeSpan.FromMilliseconds(600);
                e.EndSilenceTimeoutAmbiguous = TimeSpan.FromMilliseconds(800);
                e.SpeechDetected += delegate { if (DateTime.UtcNow < until) question = true; };
                e.SpeechRecognized += delegate(object o, SpeechRecognizedEventArgs x) { Heard(x.Result, false); };
                e.SpeechRecognitionRejected += delegate(object o, SpeechRecognitionRejectedEventArgs x) { Heard(x.Result, true); };
                bool over = false;
                e.RecognizeCompleted += delegate { over = true; };
                MicStream m = new MicStream(mic.StandardOutput.BaseStream);
                e.SetInputToAudioStream(m, new SpeechAudioFormatInfo(16000, AudioBitsPerSample.Sixteen, AudioChannel.Mono));
                e.RecognizeAsync(RecognizeMode.Multiple);
                Say("ready");
                while (!over && !(m.Ended && mic.HasExited)) {
                    Thread.Sleep(500);
                    if (parent > 0) { try { Process.GetProcessById(parent); } catch (ArgumentException) { return; } }
                }
                Thread.Sleep(1500);                       // what was still being worked out
                Say("error the microphone stopped");
            }
        } finally { try { if (!mic.HasExited) mic.Kill(); } catch (InvalidOperationException) { } }
    }
}
'@
[Ears]::Run($ffmpeg, $source, $names, $outdir, $confidence, $armed, $parent, $filter, $like, $learned, [bool]$trace)
} catch { [Console]::Out.WriteLine('@@error ' + ($_.Exception.Message -replace '\s+', ' ')) }
[Environment]::Exit(0)
