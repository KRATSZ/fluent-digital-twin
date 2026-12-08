// probe_records.cs - 用记录类的 ToString() 反推官方 GWL 字段格式
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class Rec
{
    static List<string> _dirs = new List<string>();

    public static void Setup(string coreDir)
    {
        _dirs.Add(Path.Combine(coreDir, "Recent", "dll"));
        _dirs.Add(Path.Combine(coreDir, "Recent"));
        _dirs.Add(coreDir);
        _dirs.Add(@"C:\Program Files (x86)\Tecan\FluentControl");
        AppDomain.CurrentDomain.AssemblyResolve += OnResolve;
        foreach (var d in _dirs)
        {
            if (!Directory.Exists(d)) continue;
            foreach (var f in Directory.GetFiles(d, "*.dll")) { try { Assembly.LoadFrom(f); } catch { } }
        }
    }

    static Assembly OnResolve(object s, ResolveEventArgs e)
    {
        try
        {
            var an = new AssemblyName(e.Name);
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
                if (a.GetName().Name == an.Name) return a;
            foreach (var d in _dirs)
            {
                var p = Path.Combine(d, an.Name + ".dll");
                if (File.Exists(p)) return Assembly.LoadFrom(p);
            }
        }
        catch { }
        return null;
    }

    static void Log(string s) { Console.WriteLine(s); }

    static string Root(Exception ex)
    {
        var e = ex; int g = 0;
        while (e.InnerException != null && g++ < 6) e = e.InnerException;
        try { return e.GetType().FullName + ": " + (e.Message ?? "").Replace("\r", " ").Replace("\n", " "); }
        catch { return "?"; }
    }

    public static int Run()
    {
        var asm = AppDomain.CurrentDomain.GetAssemblies()
            .FirstOrDefault(a => a.GetName().Name == "Tecan.Core.Worklist.Parser");
        if (asm == null) { Log("parser assembly 未加载"); return 1; }
        Type[] types;
        try { types = asm.GetTypes(); }
        catch (ReflectionTypeLoadException rtle) { types = rtle.Types.Where(t => t != null).ToArray(); }

        string[] wanted = { "Aspirate", "Dispense", "Wash", "Break", "Comment",
                            "Flush", "SetDitiType", "DecontaminationWash", "WashTips" };

        foreach (var name in wanted)
        {
            var t = types.FirstOrDefault(x => x.Name == name && x.Namespace != null
                                              && x.Namespace.Contains("Records"));
            if (t == null) { Log("  [" + name + "] 未找到"); continue; }
            Log("");
            Log("=========== " + name + " (" + t.FullName + ") ===========");

            // 字段/属性（看格式顺序）
            var props = t.GetProperties(BindingFlags.Public | BindingFlags.Instance)
                         .Select(p => p.Name).ToArray();
            if (props.Length > 0) Log("  props: " + string.Join(", ", props));

            // 尝试无参构造 + ToString
            object inst = null;
            try { inst = Activator.CreateInstance(t); }
            catch (Exception ex) { Log("  无参构造失败: " + Root(ex)); }

            if (inst != null)
            {
                var ts = t.GetMethod("ToString", Type.EmptyTypes);
                if (ts != null)
                {
                    try
                    {
                        var s = Convert.ToString(ts.Invoke(inst, null));
                        Log("  ToString() = \"" + (s ?? "") + "\"");
                        Log("  字段数（按分号切） = " + ((s ?? "").Split(';').Length));
                    }
                    catch (Exception ex) { Log("  ToString 失败: " + Root(ex)); }
                }
                else Log("  没有 ToString");
            }

            // 看私有字段名（前缀 + 顺序）
            var fields = t.GetFields(BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Instance)
                          .Select(f => f.Name).Take(14).ToArray();
            if (fields.Length > 0) Log("  fields: " + string.Join(", ", fields));
        }

        // 基类字段（真正的 GWL 字段多半在基类）
        Log("");
        Log("=========== 记录基类字段 ===========");
        foreach (var bn in new[] { "WorklistRecordBase", "AdwRecordBase", "RecordBase" })
        {
            var bt = types.FirstOrDefault(x => x.Name == bn);
            if (bt == null) continue;
            Log("  " + bt.FullName);
            foreach (var f in bt.GetFields(BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Instance))
                Log("    " + f.FieldType.Name + " " + f.Name);
        }

        Log("[done]");
        return 0;
    }
}

public class RecMain
{
    public static int Main(string[] args)
    {
        Rec.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return Rec.Run();
    }
}
