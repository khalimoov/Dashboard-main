// IT-Portal уведомления — значок возле часов: новые сообщения чата портала как уведомления Windows,
// даже когда браузер закрыт. Сборка — build.bat рядом (компилятор C#, который есть в каждой Windows), результат —
// itportal-notify.exe рядом же; портал отдаёт его в «Администрирование → Программы» (portal/tools/__init__.py)
// и сотрудникам — в меню «Уведомления на компьютер» (/notify/).
//
// Как работает:
//   * адрес портала: из конца самого файла (портал дописывает его при скачивании), из /server:<адрес>
//     или спрашивает при первом запуске;
//   * подключение без пароля: программа открывает в браузере /notify/link?code=…, человек (уже вошедший в портал)
//     нажимает «Подключить», программа забирает свой ключ (/notify/api/device/claim). Ключ хранится в
//     %LOCALAPPDATA%\IT-CORP\notify.ini, зашифрованный для этого пользователя Windows (DPAPI);
//   * ждёт «есть новое» у доставки чата (долгий запрос /chat/events/wait, до 25 с), затем спрашивает
//     /notify/api/device/state — счётчик и самое новое непрочитанное — и показывает уведомление;
//   * копирует себя в %LOCALAPPDATA%\IT-Portal и ставит в автозапуск (меню значка — «Запускать вместе с Windows»);
//     лежит в папке программ комбината C:\ItPortal (на неё — исключение Kaspersky) — работает прямо оттуда, не копируясь;
//   * itportal-notify.exe /allusers (от администратора, например задачей Kaspersky Security Center) — автозапуск
//     для всех пользователей компьютера (HKLM\...\Run), /allusers-off — убрать его. Окно при этом не открывается.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("IT-Portal уведомления")]
[assembly: AssemblyDescription("Уведомления о сообщениях чата портала IT-Portal")]
[assembly: AssemblyProduct("IT-Portal")]
[assembly: AssemblyCompany("IT-Portal")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace ItPortal.Notify
{
    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            if (Array.Exists(args, a => a.Trim().Equals("/allusers", StringComparison.OrdinalIgnoreCase)))
                { Environment.Exit(Tray.SetMachineAutostart(true)); return; }
            if (Array.Exists(args, a => a.Trim().Equals("/allusers-off", StringComparison.OrdinalIgnoreCase)))
                { Environment.Exit(Tray.SetMachineAutostart(false)); return; }
            Log.Start();
            // автозапуск для всех пользователей (HKLM) обычному пользователю не снять — галочка «Запускать вместе
            // с Windows» в меню значка тогда просто велит программе тихо выйти при входе в Windows
            if (Array.Exists(args, a => a.Trim().Equals("/autostart", StringComparison.OrdinalIgnoreCase)) && !Settings.Load().Autostart)
            {
                Log.Write("автозапуск выключен в меню значка — выход");
                return;
            }
            AppDomain.CurrentDomain.UnhandledException += (o, e) => Log.Fatal(e.ExceptionObject as Exception);
            Application.ThreadException += (o, e) => Log.Fatal(e.Exception);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            try
            {
                bool created;
                using (var mutex = new Mutex(true, @"Local\ITPORTAL-Notify", out created))
                {
                    if (!created)
                    {
                        // уже работает у этого пользователя Windows. Запустили вручную (новая версия, «ничего не
                        // происходит») — закрываем прежнюю и работаем вместо неё; из автозапуска — тихо выходим.
                        if (Array.Exists(args, a => a.Trim().Equals("/autostart", StringComparison.OrdinalIgnoreCase)))
                        {
                            Log.Write("уже запущена — выход (автозапуск)");
                            return;
                        }
                        Log.Write("уже запущена — прошу прежнюю копию выйти");
                        AskOtherToQuit();
                        try { created = mutex.WaitOne(8000); }
                        catch (AbandonedMutexException) { created = true; }
                        if (!created)
                        {
                            MessageBox.Show("Программа уведомлений уже работает — значок возле часов (может быть скрыт под стрелкой ˄).\n" +
                                            "Чтобы перезапустить: щёлкните значок правой кнопкой → «Выход», затем запустите снова.",
                                            Tray.Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
                            return;
                        }
                    }
                    ServicePointManager.DefaultConnectionLimit = 8;
                    // .NET Framework 4 по умолчанию предлагает только SSL3 / TLS 1.0 — портал за Nginx Proxy Manager
                    // (https) их не принимает: соединение рвётся, подключиться нельзя. Включаем TLS 1.2 (и 1.3, где есть).
                    try { ServicePointManager.SecurityProtocol = (SecurityProtocolType)(12288 | 3072 | 768 | 192); }
                    catch (NotSupportedException) { ServicePointManager.SecurityProtocol = (SecurityProtocolType)(3072 | 768 | 192); }
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    Log.Write("запуск");
                    Application.Run(new Tray(args));
                    Log.Write("выход");
                    GC.KeepAlive(mutex);
                }
            }
            catch (Exception e) { Log.Fatal(e); }
        }

        // сигнал «выйти» работающей копии (Tray слушает его); копия старой версии сигнала не знает —
        // тогда подсказка закрыть её через меню значка
        public const string QuitEvent = @"Local\ITPORTAL-Notify-Quit";
        static void AskOtherToQuit()
        {
            try { using (var ev = EventWaitHandle.OpenExisting(QuitEvent)) ev.Set(); }
            catch (Exception e) { Log.Write("сигнал не передан: " + e.Message); }
        }
    }

    // ------------------------------------------------------------------ журнал запуска: %LOCALAPPDATA%\IT-CORP\notify.log
    // Последние запуски и ошибки — чтобы понять, почему программа не появилась возле часов.
    static class Log
    {
        static readonly object Lock = new object();
        static string FilePath { get { return Path.Combine(Settings.Dir, "notify.log"); } }

        public static void Start()
        {
            try
            {
                Directory.CreateDirectory(Settings.Dir);
                var fi = new FileInfo(FilePath);
                if (fi.Exists && fi.Length > 200000) fi.Delete();
            }
            catch { }
            Write("---- " + Application.ExecutablePath + " " + string.Join(" ", Environment.GetCommandLineArgs(), 1,
                                                                             Environment.GetCommandLineArgs().Length - 1));
        }

        public static void Write(string text)
        {
            lock (Lock)
            {
                try { File.AppendAllText(FilePath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + text + "\r\n", Encoding.UTF8); }
                catch { }
            }
        }

        public static void Fatal(Exception e)
        {
            Write("ОШИБКА: " + e);
            try
            {
                MessageBox.Show("Программа уведомлений остановилась из-за ошибки:\n\n" + (e == null ? "неизвестная ошибка" : e.Message) +
                                "\n\nПодробности — в файле " + FilePath, Tray.Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            catch { }
            Environment.Exit(1);
        }
    }

    // ------------------------------------------------------------------ настройки (%LOCALAPPDATA%\IT-CORP\notify.ini)
    class Settings
    {
        public string Server = "", Token = "", Name = "";
        public long Seen, SeenTasks;
        public bool Autostart = true;
        public bool Existed;   // настройки уже были — программа запускалась у этого пользователя раньше
        static readonly object Lock = new object();
        static readonly byte[] Entropy = Encoding.UTF8.GetBytes("IT-Portal notify");

        public static string Dir
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "IT-Portal"); }
        }
        static string FilePath { get { return Path.Combine(Dir, "notify.ini"); } }

        public static Settings Load()
        {
            var s = new Settings();
            s.Existed = File.Exists(FilePath);
            try
            {
                foreach (var line in File.ReadAllLines(FilePath, Encoding.UTF8))
                {
                    int i = line.IndexOf('=');
                    if (i < 1) continue;
                    string k = line.Substring(0, i).Trim(), v = line.Substring(i + 1).Trim();
                    if (k == "server") s.Server = v;
                    else if (k == "name") s.Name = v;
                    else if (k == "seen") long.TryParse(v, out s.Seen);
                    else if (k == "seen_tasks") long.TryParse(v, out s.SeenTasks);
                    else if (k == "autostart") s.Autostart = v != "0";
                    else if (k == "token" && v.Length > 0)
                    {
                        try
                        {
                            s.Token = Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(v), Entropy,
                                                                                       DataProtectionScope.CurrentUser));
                        }
                        catch { s.Token = ""; }  // файл с чужого компьютера или от другого пользователя — подключиться заново
                    }
                }
            }
            catch { }
            return s;
        }

        public void Save()
        {
            lock (Lock)
            {
                try
                {
                    Directory.CreateDirectory(Dir);
                    string tok = Token.Length > 0
                        ? Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(Token), Entropy, DataProtectionScope.CurrentUser))
                        : "";
                    File.WriteAllText(FilePath, "server=" + Server + "\r\nname=" + Name + "\r\nseen=" + Seen + "\r\nseen_tasks=" + SeenTasks +
                                      "\r\nautostart=" + (Autostart ? "1" : "0") + "\r\ntoken=" + tok + "\r\n", Encoding.UTF8);
                }
                catch { }
            }
        }
    }

    // ------------------------------------------------------------------ значок возле часов
    class Tray : ApplicationContext
    {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run", RunName = "IT-Portal уведомления";
        public const string Title = "IT-Portal уведомления";
        readonly Settings s;
        readonly NotifyIcon icon;
        readonly Control ui;
        readonly Icon iconPlain, iconBadge, iconOff;
        readonly ToolStripMenuItem miHead, miConnect, miForget, miAuto;
        readonly JavaScriptSerializer json = new JavaScriptSerializer();
        readonly ManualResetEvent wake = new ManualResetEvent(false);
        volatile bool stop, pairing;
        long balloonConv;
        string balloonUrl = "";   // уведомление «TO DO» — открыть задачу
        bool balloonPair;         // уведомление «не подключено» — щелчок начинает подключение
        readonly bool firstRunDone;
        int unread, unreadTasks;
        string status = "";

        public Tray(string[] args)
        {
            ui = new Control();
            ui.CreateControl();  // через него — в поток окна из фонового потока
            s = Settings.Load();
            firstRunDone = s.Existed;
            foreach (var a in args)
            {
                string x = a.Trim();
                if (x.StartsWith("/server:", StringComparison.OrdinalIgnoreCase) || x.StartsWith("--server=", StringComparison.OrdinalIgnoreCase))
                    s.Server = Clean(x.Substring(x.IndexOf(x.StartsWith("/") ? ':' : '=') + 1));
            }
            if (s.Server.Length == 0) s.Server = Clean(ServerFromFile());
            if (s.Server.Length == 0) s.Server = Clean(Ask());
            if (s.Server.Length == 0) { ExitThreadCore(); Environment.Exit(0); }
            s.Save();
            Install();

            iconPlain = MakeIcon(false, false);
            iconBadge = MakeIcon(true, false);
            iconOff = MakeIcon(false, true);
            var menu = new ContextMenuStrip();
            miHead = new ToolStripMenuItem(Title) { Enabled = false };
            var miChat = new ToolStripMenuItem("Открыть чат", null, (o, e) => Open("/chat/"));
            miChat.Font = new Font(miChat.Font, FontStyle.Bold);
            miConnect = new ToolStripMenuItem("Подключить к учётной записи…", null, (o, e) => StartPairing());
            miForget = new ToolStripMenuItem("Отключить этот компьютер", null, (o, e) => Forget());
            miAuto = new ToolStripMenuItem("Запускать вместе с Windows", null, (o, e) => { s.Autostart = !s.Autostart; s.Save(); SetAutostart(); RefreshMenu(); });
            menu.Items.AddRange(new ToolStripItem[] {
                miHead, new ToolStripSeparator(), miChat,
                new ToolStripMenuItem("Открыть портал", null, (o, e) => Open("/")),
                new ToolStripSeparator(), miConnect, miForget, miAuto, new ToolStripSeparator(),
                new ToolStripMenuItem("Выход", null, (o, e) => Quit()) });
            icon = new NotifyIcon { Icon = iconOff, Text = Title, ContextMenuStrip = menu, Visible = true };
            icon.DoubleClick += (o, e) => { if (s.Token.Length > 0) Open("/chat/"); else StartPairing(); };
            icon.BalloonTipClicked += (o, e) =>
            {
                if (balloonPair) StartPairing();
                else if (balloonUrl.Length > 0) Open(balloonUrl);
                else if (balloonConv > 0) Open("/chat/#c" + balloonConv);
            };
            RefreshMenu();

            bool auto = Array.Exists(args, a => a.Trim().Equals("/autostart", StringComparison.OrdinalIgnoreCase));
            Log.Write("портал " + s.Server + (s.Token.Length > 0 ? ", подключена" : ", не подключена") + (auto ? ", автозапуск" : ""));
            if (s.Token.Length == 0 && auto && firstRunDone)
                // не подключались — при каждом входе в Windows браузер сам не открываем, только напоминаем
                Balloon(Title, "Уведомления не подключены. Щёлкните здесь, чтобы подключить этот компьютер к своей учётной записи портала.", 0, "", true);
            else if (s.Token.Length == 0)
            {
                Balloon(Title, "Программа работает — значок возле часов. Подтвердите подключение в браузере: кнопка «Подключить».", 0);
                StartPairing();
            }
            else if (!auto)
                Balloon(Title, "Программа работает — значок возле часов. Уведомления о сообщениях чата и «TO DO» будут приходить сюда.", 0);
            var t = new Thread(Loop) { IsBackground = true, Name = "notify" };
            t.Start();
            // запустили новую копию вручную — эта выходит и уступает место
            var quit = new EventWaitHandle(false, EventResetMode.AutoReset, Program.QuitEvent);
            new Thread(() => { quit.WaitOne(); Log.Write("выход по просьбе новой копии"); Ui(Quit); }) { IsBackground = true, Name = "quit" }.Start();
        }

        // ---- адрес портала
        static string Clean(string url)
        {
            url = (url ?? "").Trim().TrimEnd('/');
            if (url.Length > 0 && !url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) &&
                !url.StartsWith("https://", StringComparison.OrdinalIgnoreCase)) url = "http://" + url;
            return url;
        }

        static string ServerFromFile()
        {
            // портал дописывает в конец скачиваемого файла: \r\nITPORTAL-SERVER:<адрес>\r\n
            try
            {
                using (var f = new FileStream(Application.ExecutablePath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                {
                    int n = (int)Math.Min(4096, f.Length);
                    var buf = new byte[n];
                    f.Seek(-n, SeekOrigin.End);
                    f.Read(buf, 0, n);
                    string tail = Encoding.UTF8.GetString(buf);
                    int i = tail.LastIndexOf("ITPORTAL-SERVER:", StringComparison.Ordinal);
                    if (i < 0) return "";
                    string v = tail.Substring(i + 14);
                    int e = v.IndexOfAny(new[] { '\r', '\n', '\0' });
                    return e >= 0 ? v.Substring(0, e) : v;
                }
            }
            catch { return ""; }
        }

        static string Ask()
        {
            using (var f = new Form { Text = Title, FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                                      StartPosition = FormStartPosition.CenterScreen, ClientSize = new Size(420, 130), TopMost = true })
            {
                var l = new Label { Text = "Адрес портала IT-Portal (как в браузере), например http://192.168.0.10:8100", Left = 12, Top = 12, Width = 396, Height = 34 };
                var tb = new TextBox { Left = 12, Top = 50, Width = 396 };
                var ok = new Button { Text = "Готово", Left = 252, Top = 88, Width = 75, DialogResult = DialogResult.OK };
                var no = new Button { Text = "Отмена", Left = 333, Top = 88, Width = 75, DialogResult = DialogResult.Cancel };
                f.Controls.AddRange(new Control[] { l, tb, ok, no });
                f.AcceptButton = ok; f.CancelButton = no;
                return f.ShowDialog() == DialogResult.OK ? tb.Text : "";
            }
        }

        // ---- установка: копия в %LOCALAPPDATA%\IT-Portal и автозапуск.
        // Из папки программ комбината (C:\ItPortal, D:\ItPortal… — в корне диска) не копируется: работает прямо оттуда,
        // там её видит исключение Kaspersky; прежняя копия в профиле тогда удаляется.
        static string InstalledPath { get { return Path.Combine(Settings.Dir, "itportal-notify.exe"); } }
        static string Me { get { return Path.GetFullPath(Application.ExecutablePath); } }

        static bool InCompanyDir
        {
            get
            {
                try
                {
                    string dir = Path.GetDirectoryName(Me).TrimEnd('\\');
                    return string.Equals(dir, Path.Combine(Path.GetPathRoot(Me), "ItPortal"), StringComparison.OrdinalIgnoreCase);
                }
                catch { return false; }
            }
        }

        static string AutostartPath { get { return InCompanyDir || !File.Exists(InstalledPath) ? Me : InstalledPath; } }

        void Install()
        {
            try
            {
                bool installed = string.Equals(Me, Path.GetFullPath(InstalledPath), StringComparison.OrdinalIgnoreCase);
                if (InCompanyDir)
                {
                    if (File.Exists(InstalledPath)) { File.Delete(InstalledPath); Log.Write("копия в профиле удалена — работаю из " + Me); }
                }
                else if (!installed)
                {
                    Directory.CreateDirectory(Settings.Dir);
                    File.Copy(Me, InstalledPath, true);
                }
            }
            catch (Exception e) { Log.Write("установка: " + e.Message); }
            SetAutostart();
        }

        // автозапуск этого пользователя (HKCU). Если уже есть общий для компьютера (HKLM, ключ /allusers),
        // свой не нужен: программа запускалась бы дважды (вторая копия тихо выйдет, но это лишнее)
        void SetAutostart()
        {
            try
            {
                bool machine;
                using (var m = Registry.LocalMachine.OpenSubKey(RunKey)) machine = m != null && m.GetValue(RunName) != null;
                using (var k = Registry.CurrentUser.CreateSubKey(RunKey))
                {
                    if (s.Autostart && !machine)
                        k.SetValue(RunName, "\"" + AutostartPath + "\" /autostart");
                    else if (k.GetValue(RunName) != null)
                        k.DeleteValue(RunName, false);
                }
            }
            catch { }
        }

        // itportal-notify.exe /allusers | /allusers-off — от администратора; код выхода 0 — готово, 1 — нет прав или ошибка
        public static int SetMachineAutostart(bool on)
        {
            try
            {
                using (var k = Registry.LocalMachine.CreateSubKey(RunKey))
                {
                    if (on) k.SetValue(RunName, "\"" + Me + "\" /autostart");
                    else if (k.GetValue(RunName) != null) k.DeleteValue(RunName, false);
                }
                return 0;
            }
            catch { return 1; }
        }

        // ---- обмен с порталом
        /* Портал — свой сервер в сети, к нему идём напрямую: прокси из настроек Windows (например 127.0.0.1:3128)
           внутренний адрес часто не открывает. Не достучались напрямую — пробуем через прокси Windows, и наоборот;
           удачный способ запоминаем. */
        static volatile bool viaProxy;

        static string Http(string method, string url, string body, string token, int timeoutMs, out int code)
        {
            try { return Http1(method, url, body, token, timeoutMs, viaProxy, out code); }
            catch (WebException e)
            {
                if (e.Response != null || e.Status == WebExceptionStatus.Timeout && method == "GET") throw;
                Log.Write((viaProxy ? "через прокси" : "напрямую") + ": " + e.Status + " " + e.Message);
                string r = Http1(method, url, body, token, timeoutMs, !viaProxy, out code);
                viaProxy = !viaProxy;
                Log.Write("соединение есть " + (viaProxy ? "через прокси Windows" : "напрямую"));
                return r;
            }
        }

        static string Http1(string method, string url, string body, string token, int timeoutMs, bool proxy, out int code)
        {
            var rq = (HttpWebRequest)WebRequest.Create(url);
            if (proxy)
            {
                rq.Proxy = WebRequest.GetSystemWebProxy();
                rq.Proxy.Credentials = CredentialCache.DefaultCredentials;
            }
            else rq.Proxy = null;
            rq.Method = method;
            rq.Timeout = timeoutMs;
            rq.ReadWriteTimeout = timeoutMs;
            rq.UserAgent = "IT-Portal-Notify/1.0";
            rq.KeepAlive = true;
            if (!string.IsNullOrEmpty(token)) rq.Headers["Authorization"] = "Bearer " + token;
            if (body != null)
            {
                var b = Encoding.UTF8.GetBytes(body);
                rq.ContentType = "application/json; charset=utf-8";
                rq.ContentLength = b.Length;
                using (var st = rq.GetRequestStream()) st.Write(b, 0, b.Length);
            }
            HttpWebResponse r;
            try { r = (HttpWebResponse)rq.GetResponse(); }
            catch (WebException e)
            {
                r = e.Response as HttpWebResponse;
                if (r == null) throw;
            }
            using (r)
            using (var rd = new StreamReader(r.GetResponseStream(), Encoding.UTF8))
            {
                code = (int)r.StatusCode;
                return rd.ReadToEnd();
            }
        }

        Dictionary<string, object> Parse(string text)
        {
            try { return json.Deserialize<Dictionary<string, object>>(text) ?? new Dictionary<string, object>(); }
            catch { return new Dictionary<string, object>(); }
        }

        static string Str(Dictionary<string, object> d, string k)
        {
            object v;
            return d != null && d.TryGetValue(k, out v) && v != null ? Convert.ToString(v, CultureInfo.InvariantCulture) : "";
        }

        void Loop()
        {
            int fails = 0;
            bool waitOk = true;
            DateTime waitRetry = DateTime.MinValue;
            while (!stop)
            {
                string token = s.Token;
                if (token.Length == 0) { Pause(1000); continue; }
                try
                {
                    int code;
                    string body = Http("GET", s.Server + "/notify/api/device/state", null, token, 20000, out code);
                    if (code == 401) { Disconnected(); continue; }
                    if (code != 200) throw new Exception("HTTP " + code);
                    var st = Parse(body);
                    HandleState(st);
                    fails = 0;
                    string wait = Str(st, "wait");
                    if (wait.Length > 0 && (waitOk || DateTime.Now > waitRetry))
                    {
                        try
                        {
                            int wc;
                            string wb = Http("GET", wait, null, token, 45000, out wc);
                            if (wc == 200)
                            {
                                waitOk = true;
                                // новое: чуть подождать — если человек смотрит эту переписку в браузере, она уже прочитана
                                if (wb.Contains("\"chat\"")) Pause(1500);
                                continue;
                            }
                            throw new Exception("wait " + wc);
                        }
                        catch
                        {
                            if (stop) break;
                            waitOk = false;                          // доставка недоступна — спрашиваем сами
                            waitRetry = DateTime.Now.AddMinutes(10); // и через 10 минут пробуем её снова
                        }
                    }
                    Pause(8000);
                }
                catch
                {
                    fails++;
                    Ui(() => { status = "нет связи с порталом"; RefreshMenu(); });
                    Pause(Math.Min(60, 5 * fails) * 1000);
                }
            }
        }

        void Pause(int ms) { wake.WaitOne(ms); wake.Reset(); }

        void HandleState(Dictionary<string, object> st)
        {
            int n;
            int.TryParse(Str(st, "n"), out n);
            string name = Str(st, "name");
            object lastObj, tasksObj;
            var last = st.TryGetValue("last", out lastObj) ? lastObj as Dictionary<string, object> : null;
            var tasks = st.TryGetValue("tasks", out tasksObj) ? tasksObj as Dictionary<string, object> : null;
            int tn = 0;
            if (tasks != null) int.TryParse(Str(tasks, "n"), out tn);
            HandleTasks(tasks);
            Ui(() =>
            {
                unread = n;
                unreadTasks = tn;
                status = "";
                if (name.Length > 0 && name != s.Name) { s.Name = name; s.Save(); }
                RefreshMenu();
            });
            if (last == null) return;
            long id;
            if (!long.TryParse(Str(last, "id"), out id) || id <= s.Seen) return;
            s.Seen = id;
            s.Save();
            DateTimeOffset at;
            if (DateTimeOffset.TryParse(Str(last, "at"), CultureInfo.InvariantCulture, DateTimeStyles.None, out at) &&
                DateTimeOffset.UtcNow - at > TimeSpan.FromMinutes(5)) return;  // старое (компьютер включили утром) — без уведомления
            long conv;
            long.TryParse(Str(last, "c"), out conv);
            string who = Str(last, "a"), text = Str(last, "b"), file = Str(last, "f");
            if (text.Length == 0) text = file.Length > 0 ? "📎 " + file : "Новое сообщение";
            string title = Str(last, "k") == "dm" ? who : Str(last, "t");
            if (Str(last, "k") != "dm") text = who + ": " + text;
            Ui(() => Balloon(title.Length > 0 ? title : Title, text, conv));
        }

        // «TO DO»: назначили, упомянули, комментарий… — своим номером «просмотренного» (seen_tasks)
        void HandleTasks(Dictionary<string, object> tasks)
        {
            object lo;
            var last = tasks != null && tasks.TryGetValue("last", out lo) ? lo as Dictionary<string, object> : null;
            if (last == null) return;
            long id;
            if (!long.TryParse(Str(last, "id"), out id) || id <= s.SeenTasks) return;
            bool first = s.SeenTasks == 0;
            s.SeenTasks = id;
            s.Save();
            DateTimeOffset at;
            if (first || (DateTimeOffset.TryParse(Str(last, "at"), CultureInfo.InvariantCulture, DateTimeStyles.None, out at) &&
                          DateTimeOffset.UtcNow - at > TimeSpan.FromMinutes(5))) return;
            string title = "TO DO: " + Str(last, "title"), text = Str(last, "body"), url = Str(last, "url");
            Ui(() => Balloon(title, text.Length > 0 ? text : "Новое во «Входящих»", 0, url));
        }

        void Disconnected()
        {
            s.Token = "";
            s.Save();
            Ui(() =>
            {
                RefreshMenu();
                Balloon(Title, "Этот компьютер отключён от портала. Чтобы снова получать уведомления — «Подключить к учётной записи» в меню значка.", 0);
            });
        }

        // ---- подключение без пароля: подтверждение в браузере
        void StartPairing()
        {
            if (pairing) return;
            pairing = true;
            RefreshMenu();
            var rnd = new byte[24];
            using (var g = RandomNumberGenerator.Create()) g.GetBytes(rnd);
            var sb = new StringBuilder();
            foreach (var b in rnd) sb.Append(b.ToString("x2"));
            string code = sb.ToString();
            string pc = Environment.MachineName + " (" + Environment.UserName + ")";
            Open("/notify/link?code=" + code + "&pc=" + Uri.EscapeDataString(pc));
            new Thread(() =>
            {
                DateTime end = DateTime.Now.AddMinutes(15);
                while (!stop && DateTime.Now < end)
                {
                    try
                    {
                        int c;
                        string b = Http("POST", s.Server + "/notify/api/device/claim", "{\"code\":\"" + code + "\"}", null, 15000, out c);
                        if (c == 200)
                        {
                            var d = Parse(b);
                            s.Token = Str(d, "token");
                            s.Name = Str(d, "name");
                            s.Seen = Math.Max(s.Seen, 0);
                            s.Save();
                            Ui(() => Balloon(Title, "Готово: уведомления о сообщениях для «" + s.Name + "» будут приходить на этот компьютер.", 0));
                            wake.Set();
                            break;
                        }
                        if (c == 403)
                        {
                            string err = Str(Parse(b), "error");
                            Ui(() => Balloon(Title, err.Length > 0 ? err : "Подключение не подтверждено.", 0));
                            break;
                        }
                    }
                    catch { }
                    Thread.Sleep(2000);
                }
                pairing = false;
                Ui(RefreshMenu);
            }) { IsBackground = true }.Start();
        }

        void Forget()
        {
            string token = s.Token;
            if (token.Length == 0) return;
            if (MessageBox.Show("Отключить этот компьютер? Уведомления о сообщениях перестанут приходить сюда.", Title,
                                MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
            try { int c; Http("POST", s.Server + "/notify/api/device/forget", "{}", token, 10000, out c); } catch { }
            s.Token = "";
            s.Save();
            unread = 0; unreadTasks = 0;
            RefreshMenu();
        }

        // ---- окно и значок
        void Ui(Action a)
        {
            try { if (!stop && ui.IsHandleCreated) ui.BeginInvoke(a); } catch { }
        }

        void Balloon(string title, string text, long conv, string url = "", bool pair = false)
        {
            balloonPair = pair;
            balloonConv = conv;
            balloonUrl = url;
            icon.ShowBalloonTip(10000, Cut(title, 60), Cut(text, 250), ToolTipIcon.None);
        }

        static string Cut(string t, int n) { return t.Length <= n ? t : t.Substring(0, n - 1) + "…"; }

        void RefreshMenu()
        {
            bool on = s.Token.Length > 0;
            miHead.Text = on ? "Подключено: " + (s.Name.Length > 0 ? s.Name : "учётная запись портала") : (pairing ? "Ждём «Подключить» в браузере…" : "Не подключено к порталу");
            miConnect.Visible = !on;
            miConnect.Enabled = !pairing;
            miForget.Visible = on;
            miAuto.Checked = s.Autostart;
            if (icon == null) return;
            icon.Icon = !on || status.Length > 0 ? iconOff : unread + unreadTasks > 0 ? iconBadge : iconPlain;
            string tip = !on ? "не подключено" : status.Length > 0 ? status
                : unread + unreadTasks == 0 ? "нового нет"
                : (unread > 0 ? "сообщений: " + unread : "") + (unread > 0 && unreadTasks > 0 ? ", " : "") +
                  (unreadTasks > 0 ? "TO DO: " + unreadTasks : "");
            icon.Text = Cut("IT-Portal — " + tip, 63);
        }

        void Open(string path)
        {
            try { Process.Start(s.Server + path); } catch { }
        }

        void Quit()
        {
            stop = true;
            wake.Set();
            icon.Visible = false;
            ExitThread();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing && icon != null) icon.Dispose();
            base.Dispose(disposing);
        }

        // ---- рисунок значка: облачко чата на цвете портала; есть непрочитанное — красная точка; нет связи — серый
        [DllImport("user32.dll")]
        static extern bool DestroyIcon(IntPtr h);

        static Icon MakeIcon(bool badge, bool off)
        {
            using (var bmp = new Bitmap(32, 32))
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);
                using (var p = Rounded(new RectangleF(1, 1, 30, 30), 8))
                using (var b = new SolidBrush(off ? Color.FromArgb(120, 130, 140) : Color.FromArgb(11, 102, 112)))
                    g.FillPath(b, p);
                using (var p = Rounded(new RectangleF(7, 8, 18, 13), 4))
                using (var w = new SolidBrush(Color.White))
                {
                    g.FillPath(w, p);
                    g.FillPolygon(w, new[] { new PointF(10, 19), new PointF(10, 25), new PointF(16, 20) });
                }
                using (var d = new SolidBrush(off ? Color.FromArgb(120, 130, 140) : Color.FromArgb(11, 102, 112)))
                    foreach (int x in new[] { 11, 15, 19 }) g.FillEllipse(d, x, 13, 3, 3);
                if (badge)
                {
                    g.FillEllipse(Brushes.White, 19, 0, 13, 13);
                    using (var r = new SolidBrush(Color.FromArgb(225, 29, 72))) g.FillEllipse(r, 20.5f, 1.5f, 10, 10);
                }
                IntPtr h = bmp.GetHicon();
                var ic = (Icon)Icon.FromHandle(h).Clone();
                DestroyIcon(h);
                return ic;
            }
        }

        static GraphicsPath Rounded(RectangleF r, float rad)
        {
            var p = new GraphicsPath();
            float d = rad * 2;
            p.AddArc(r.X, r.Y, d, d, 180, 90);
            p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }
    }
}
