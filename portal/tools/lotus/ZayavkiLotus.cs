// Mercury (заявки ИТ) -> Lotus Notes: скачать файл заявки по ссылке из браузера и открыть новое письмо с вложением.
// Браузер запускает программу по ссылке zayavki-mail:?u=<ссылка на файл>&n=<имя файла>&s=<тема письма>.
// Собирает установщик (setup.cmd) компилятором .NET Framework, который есть в Windows; платформа x86 —
// Lotus Notes 32-битный, его объекты автоматизации (Notes.NotesSession) видны только 32-битным программам.
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Mercury — письмо в Lotus Notes")]
[assembly: AssemblyProduct("Mercury")]
[assembly: AssemblyVersion("1.0.0.0")]

static class Program
{
    const string Title = "Mercury — отправка по почте";
    const short EmbedAttachment = 1454;

    // Журнал ошибок — %TEMP%\ZayavkiLotus\error.log: его можно прислать, если что-то не так
    static readonly string Dir = Path.Combine(Path.GetTempPath(), "ZayavkiLotus");

    static int Fail(string msg)
    {
        try
        {
            Directory.CreateDirectory(Dir);
            File.AppendAllText(Path.Combine(Dir, "error.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " +
                               msg.Replace("\n", " ") + Environment.NewLine);
        }
        catch (Exception) { }
        if (Environment.GetEnvironmentVariable("ZAYAVKI_LOTUS_QUIET") != "1")
            MessageBox.Show(msg, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }

    // Объекты Notes (OLE) — вызовы через IDispatch по имени: так работает с любой версией клиента
    static object Call(object obj, string method, params object[] args)
    {
        return obj.GetType().InvokeMember(method, BindingFlags.InvokeMethod, null, obj, args);
    }

    static Dictionary<string, string> Parse(string link)
    {
        var q = new Dictionary<string, string>();
        int i = link.IndexOf('?');
        foreach (string pair in link.Substring(i + 1).Split('&'))
        {
            int eq = pair.IndexOf('=');
            if (eq > 0) q[pair.Substring(0, eq)] = Uri.UnescapeDataString(pair.Substring(eq + 1));
        }
        return q;
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 0)
        {
            MessageBox.Show("Помощник установлен. Он запускается кнопкой «Отправить по почте» в карточке заявки.", Title);
            return 0;
        }
        var q = Parse(args[0]);
        if (!q.ContainsKey("u") || !q.ContainsKey("n"))
            return Fail("Неверная ссылка: нет адреса или имени файла заявки.");

        string file;
        try
        {
            Directory.CreateDirectory(Dir);
            file = Path.Combine(Dir, q["n"]);
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            using (var web = new WebClient())
            {
                web.UseDefaultCredentials = true;
                web.DownloadFile(q["u"], file);
            }
        }
        catch (Exception e)
        {
            return Fail("Не удалось скачать файл заявки.\n\n" + e.Message +
                        "\n\nСсылка действует 10 минут — нажмите «Отправить по почте» ещё раз.");
        }

        try
        {
            object session = Activator.CreateInstance(Type.GetTypeFromProgID("Notes.NotesSession", true));
            object db = Call(session, "GetDatabase", "", "");
            Call(db, "OpenMail");
            object doc = Call(db, "CreateDocument");
            Call(doc, "ReplaceItemValue", "Form", "Memo");
            Call(doc, "ReplaceItemValue", "Subject", q.ContainsKey("s") ? q["s"] : Path.GetFileNameWithoutExtension(file));
            object body = Call(doc, "CreateRichTextItem", "Body");
            Call(body, "AppendText", "Заявка во вложении.");
            Call(body, "AddNewLine", (short)2);
            Call(body, "EmbedObject", EmbedAttachment, "", file);
            object ui = Activator.CreateInstance(Type.GetTypeFromProgID("Notes.NotesUIWorkspace", true));
            Call(ui, "EditDocument", true, doc);  // письмо открывается в Lotus: адресата укажете там
        }
        catch (Exception e)
        {
            Exception x = (e is TargetInvocationException && e.InnerException != null) ? e.InnerException : e;
            return Fail("Не удалось открыть новое письмо в Lotus Notes.\n\n" + x.Message +
                        "\n\nПроверьте, что Lotus Notes запускается и вы в нём вошли.");
        }
        return 0;
    }
}
