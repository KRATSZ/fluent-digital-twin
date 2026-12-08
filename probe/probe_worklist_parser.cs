// probe_worklist_parser.cs - 用软件自己的 Worklist Parser 校验我们生成的 GWL
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class WlProbe
{
    static List<string> _dirs = new List<string>();

    public static void Setup(string coreDir)
    {
        _dirs.Add(Path.Combine(coreDir, "Recent", "dll"));
        _dirs.Add(Path.Combine(coreDir, "Recent"));
        _dirs.Add(coreDir);
        _dirs.Add(@"C:\Program Files (x86)\Tecan\FluentControl");
        AppDomain.CurrentDomain.AssemblyResolve += OnResolve;
        int n = 0;
        foreach (var d in _dirs)
        {
            if (!Directory.Exists(d)) continue;
            foreach (var f in Directory.GetFiles(d, "*.dll")) { try { Assembly.LoadFrom(f); n++; } catch { } }
        }
        Log("[1] preloaded = " + n);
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

    static Type T(string full)
    {
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
        { var x = a.GetType(full); if (x != null) return x; }
        return null;
    }

    static string Root(Exception ex)
    {
        var e = ex; int g = 0;
        while (e.InnerException != null && g++ < 6) e = e.InnerException;
        string tn = "?", msg = "?";
        try { tn = e.GetType().FullName; } catch { }
        try { msg = e.Message; } catch { }
        return tn + ": " + (msg ?? "(null)").Replace("\r", " ").Replace("\n", " ");
    }

    public static int Run(string gwlPath)
    {
        Log("");
        Log("=========== Tecan.Core.Worklist.Parser 里的类型 ===========");
        var asm = AppDomain.CurrentDomain.GetAssemblies()
            .FirstOrDefault(a => a.GetName().Name == "Tecan.Core.Worklist.Parser");
        if (asm == null) { Log("  程序集未加载"); return 1; }
        Log("  assembly = " + asm.FullName);

        Type[] types;
        try { types = asm.GetTypes(); }
        catch (ReflectionTypeLoadException rtle) { types = rtle.Types.Where(t => t != null).ToArray(); }

        foreach (var t in types.Where(t => t.IsPublic))
        {
            Log("  " + (t.IsInterface ? "interface " : t.IsAbstract ? "abstract  " : "class     ") + t.FullName);
            foreach (var m in t.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly))
            {
                if (m.Name.StartsWith("get_") || m.Name.StartsWith("set_")) continue;
                Log("      " + (m.IsStatic ? "static " : "") + m.ReturnType.Name + " " + m.Name +
                    "(" + string.Join(", ", m.GetParameters().Select(p => p.ParameterType.Name + " " + p.Name)) + ")");
            }
            foreach (var c in t.GetConstructors(BindingFlags.Public | BindingFlags.Instance))
            {
                Log("      ctor(" + string.Join(", ", c.GetParameters().Select(p => p.ParameterType.Name)) + ")");
            }
        }

        Log("");
        Log("=========== 尝试解析 ===========");
        Log("  文件: " + gwlPath);
        if (!File.Exists(gwlPath)) { Log("  文件不存在"); return 1; }
        var text = File.ReadAllText(gwlPath);
        Log("  大小: " + text.Length + " 字符, " + text.Split('\n').Length + " 行");

        // 找出所有带 Parse 方法的类型
        bool tried = false;
        foreach (var t in types.Where(t => t.IsPublic && !t.IsAbstract && !t.IsInterface))
        {
            foreach (var m in t.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static))
            {
                if (!m.Name.Contains("Parse") && !m.Name.Contains("Read")) continue;
                var ps = m.GetParameters();
                if (ps.Length == 0 || ps.Length > 4) continue;
                // 只试「第一个参数能接受 string / TextReader」的
                var p0 = ps[0].ParameterType;
                if (p0 != typeof(string) && p0 != typeof(TextReader) && p0 != typeof(Stream)) continue;
                tried = true;
                Log("");
                Log("  尝试 " + t.Name + "." + m.Name + "(" +
                    string.Join(", ", ps.Select(p => p.ParameterType.Name)) + ")");
                try
                {
                    object inst = m.IsStatic ? null : Activator.CreateInstance(t);
                    var args = new object[ps.Length];
                    args[0] = p0 == typeof(string) ? (object)gwlPath
                            : p0 == typeof(TextReader) ? (object)new StringReader(text)
                            : (object)new MemoryStream(System.Text.Encoding.UTF8.GetBytes(text));
                    for (int i = 1; i < ps.Length; i++)
                        if (ps[i].HasDefaultValue) args[i] = ps[i].DefaultValue;
                    else if (ps[i].ParameterType.IsValueType) args[i] = Activator.CreateInstance(ps[i].ParameterType);
                    else args[i] = null;
                    var r = m.Invoke(inst, args);
                    Log("    OK -> " + (r == null ? "null" : r.GetType().FullName));
                    Describe(r, 1);
                }
                catch (Exception ex)
                {
                    Log("    FAILED: " + Root(ex));
                }
            }
        }
        if (!tried) Log("  没有找到可调用的 Parse/Read 入口");

        Log("[done]");
        return 0;
    }

    static void Describe(object o, int depth)
    {
        if (o == null || depth > 2) return;
        var t = o.GetType();
        string asStr = o as string;
        if (asStr != null)
        {
            Log(new string(' ', depth * 2) + "= \"" + (asStr.Length > 120 ? asStr.Substring(0, 120) + "…" : asStr) + "\"");
            return;
        }
        IEnumerable asEnum = o as IEnumerable;
        if (asEnum != null && !(o is string))
        {
            int n0 = 0;
            foreach (var item in asEnum) { n0++; if (n0 > 6) break; }
            Log(new string(' ', depth * 2) + "count = " + n0);
            return;
        }
        foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.Instance))
        {
            object v = null;
            try { v = p.GetValue(o); } catch { continue; }
            if (v == null) { Log(new string(' ', depth * 2) + p.Name + " = null"); continue; }
            if (v is string || v.GetType().IsPrimitive)
            {
                Log(new string(' ', depth * 2) + p.Name + " = " + v);
            }
            else
            {
                IEnumerable ie = v as IEnumerable;
                if (ie != null)
                {
                    int n1 = 0; foreach (var x in ie) { n1++; if (n1 > 6) break; }
                    Log(new string(' ', depth * 2) + p.Name + " : " + v.GetType().Name + " (count " + n1 + ")");
                }
                else
                {
                    Log(new string(' ', depth * 2) + p.Name + " : " + v.GetType().Name);
                }
            }
        }
    }
}

public class WlMain
{
    public static int Main(string[] args)
    {
        WlProbe.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        var path = args.Length > 0 ? args[0]
            : @"D:\RE\fluentai-ot\out\mcp_demo.gwl";
        return WlProbe.Run(path);
    }
}

