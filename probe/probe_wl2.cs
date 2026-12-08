// probe_wl2.cs - 构造 Tecan.Core.Worklist.Parser.Worklist 真正解析我们的 GWL
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class Wl2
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
        try { return e.GetType().FullName + ": " + (e.Message ?? "").Replace("\r", " ").Replace("\n", " "); }
        catch { return "?"; }
    }

    public static int Run(string gwlPath)
    {
        var wlType = T("Tecan.Core.Worklist.Parser.Worklist");
        if (wlType == null) { Log("Worklist 类型缺失"); return 1; }

        Log("");
        Log("=========== Worklist 的成员 ===========");
        foreach (var p in wlType.GetProperties(BindingFlags.Public | BindingFlags.Instance))
            Log("  prop " + p.PropertyType.Name + " " + p.Name);
        foreach (var f in wlType.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance))
            Log("  field " + f.FieldType.Name + " " + f.Name);

        Log("");
        Log("=========== 尝试用 ctor(path, AvailableID, ISystemInformationProvider) ===========");
        var ctor = wlType.GetConstructors()
            .FirstOrDefault(c => c.GetParameters().Length == 3);
        if (ctor == null) { Log("  没有 3 参构造"); return 1; }
        var ps = ctor.GetParameters();
        Log("  " + string.Join(", ", ps.Select(p => p.ParameterType.FullName)));

        // AvailableID 怎么造？
        Type aidType = ps[1].ParameterType;
        Log("  AvailableID 类型 = " + aidType.FullName);
        MethodInfo aidFromString = aidType.GetMethods(BindingFlags.Public | BindingFlags.Static)
            .FirstOrDefault(m => m.Name == "op_Implicit" && m.GetParameters()[0].ParameterType == typeof(string));
        if (aidFromString != null) Log("    有 string 的隐式转换");
        var aidCtors = aidType.GetConstructors(BindingFlags.Public | BindingFlags.Instance);
        foreach (var c in aidCtors)
            Log("    ctor(" + string.Join(", ", c.GetParameters().Select(x => x.ParameterType.Name)) + ")");

        // 试着造 AvailableID
        object aid = null;
        foreach (var c in aidCtors)
        {
            try
            {
                var a = c.GetParameters().Select(x => x.ParameterType == typeof(string) ? (object)"USB:TECAN,MYRIUS,19905/LIHA:1" : null).ToArray();
                aid = c.Invoke(a);
                Log("    AvailableID 构造成功: " + aid);
                break;
            }
            catch (Exception ex) { Log("    ctor 失败: " + Root(ex)); }
        }

        // ISystemInformationProvider 从 kernel 取
        object sysInfo = null;
        try
        {
            var skType = T("Ninject.StandardKernel");
            var im = T("Ninject.Modules.INinjectModule");
            var mods = new List<Type>();
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                var n = a.GetName().Name;
                if (!n.StartsWith("Tecan")) continue;
                Type[] ts; try { ts = a.GetTypes(); } catch { continue; }
                foreach (var t in ts)
                {
                    if (!t.IsClass || t.IsAbstract) continue;
                    var b = t.BaseType;
                    while (b != null)
                    {
                        if (b.FullName == "Ninject.Modules.NinjectModule") { mods.Add(t); break; }
                        b = b.BaseType;
                    }
                }
            }
            var insts = new List<object>();
            foreach (var mt in mods) { try { insts.Add(Activator.CreateInstance(mt)); } catch { } }
            var arr = Array.CreateInstance(im, insts.Count);
            for (int i = 0; i < insts.Count; i++) arr.SetValue(insts[i], i);
            var skCtor = skType.GetConstructors().First(c => c.GetParameters().Length == 1 && c.GetParameters()[0].ParameterType.IsArray);
            object kernel = skCtor.Invoke(new object[] { arr });
            Log("  kernel 建好，模块数 " + insts.Count);

            var extType = T("Ninject.ResolutionExtensions");
            var getM = extType.GetMethods().First(m => m.Name == "Get" && m.IsGenericMethod
                && m.GetGenericArguments().Length == 1 && m.GetParameters().Length == 2);
            var iparamArr = Array.CreateInstance(T("Ninject.Parameters.IParameter"), 0);
            sysInfo = getM.MakeGenericMethod(ps[2].ParameterType).Invoke(null, new object[] { kernel, iparamArr });
            Log("  ISystemInformationProvider = " + (sysInfo == null ? "NULL" : sysInfo.GetType().Name));
        }
        catch (Exception ex) { Log("  sysInfo 获取失败: " + Root(ex)); }

        if (aid == null || sysInfo == null)
        {
            Log("  缺依赖，跳过构造");
            return 0;
        }

        Log("");
        Log("=========== 构造并解析 ===========");
        try
        {
            var wl = ctor.Invoke(new object[] { gwlPath, aid, sysInfo });
            Log("  ✅ 构造成功: " + wl.GetType().FullName);
            foreach (var p in wlType.GetProperties(BindingFlags.Public | BindingFlags.Instance))
            {
                object v = null;
                try { v = p.GetValue(wl); } catch { continue; }
                if (v == null) { Log("    " + p.Name + " = null"); continue; }
                IEnumerable ie = v as IEnumerable;
                if (ie != null)
                {
                    int n = 0; foreach (var x in ie) { n++; if (n > 200) break; }
                    Log("    " + p.Name + " count = " + n);
                }
                else Log("    " + p.Name + " = " + v);
            }
        }
        catch (Exception ex) { Log("  ❌ 失败: " + Root(ex)); }

        Log("[done]");
        return 0;
    }
}

public class Wl2Main
{
    public static int Main(string[] args)
    {
        Wl2.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        var path = args.Length > 0 ? args[0] : @"D:\RE\fluentai-ot\out\mcp_demo.gwl";
        return Wl2.Run(path);
    }
}

