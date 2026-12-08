// probe_dm_ctor.cs - build local DriverManager from kernel deps
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class DmCtorProbe
{
    static List<string> _dirs = new List<string>();
    static string _core;
    public static void Setup(string coreDir)
    {
        _core = coreDir;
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
    static Type T(string full)
    {
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
        { var x = a.GetType(full); if (x != null) return x; }
        return null;
    }
    static string Root(Exception ex)
    {
        var e = ex; int g = 0;
        while (e.InnerException != null && g++ < 5) e = e.InnerException;
        string tn = "?", msg = "?";
        try { tn = e.GetType().FullName; } catch { }
        try { msg = e.Message; } catch { }
        if (msg == null) msg = "(null message)";
        return tn + ": " + msg.Replace("\r", " ").Replace("\n", " ");
    }

    static object BuildKernel()
    {
        var skType = T("Ninject.StandardKernel");
        var im = T("Ninject.Modules.INinjectModule");
        var names = new List<string>();
        // 所有 Tecan 的 NinjectModule 全上，尽量满足依赖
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
                    if (b.FullName == "Ninject.Modules.NinjectModule") { names.Add(t.FullName); break; }
                    b = b.BaseType;
                }
            }
        }
        Log("  discovered modules = " + names.Count);
        var mods = new List<object>();
        foreach (var nm in names)
        {
            var mt = T(nm); if (mt == null) continue;
            try { mods.Add(Activator.CreateInstance(mt)); } catch { }
        }
        Log("  instantiated modules = " + mods.Count);
        var arr = Array.CreateInstance(im, mods.Count);
        for (int i = 0; i < mods.Count; i++) arr.SetValue(mods[i], i);
        var ctor = skType.GetConstructors().First(c => c.GetParameters().Length == 1 && c.GetParameters()[0].ParameterType.IsArray);
        return ctor.Invoke(new object[] { arr });
    }

    public static int Run()
    {
        Log("=========== build all-module kernel ===========");
        object kernel = null;
        try { kernel = BuildKernel(); Log("  kernel OK"); }
        catch (Exception ex) { Log("  kernel FAILED: " + Root(ex)); return 1; }

        var skType = kernel.GetType();
        var extType = T("Ninject.ResolutionExtensions");
        MethodInfo getOne = null;
        if (extType != null)
        {
            foreach (var m in extType.GetMethods())
            {
                if (m.Name != "Get" || !m.IsGenericMethod) continue;
                if (m.GetGenericArguments().Length != 1) continue;
                if (m.GetParameters().Length != 2) continue;
                getOne = m; break;
            }
        }
        Log("  ResolutionExtensions.Get<T>() found = " + (getOne != null));
        var iparamArr = Array.CreateInstance(T("Ninject.Parameters.IParameter"), 0);

        Log("");
        Log("=========== resolve DriverManager ctor deps ===========");
        var dmType = T("Tecan.Core.DriverLoading.DriverManager");
        var ctor = dmType.GetConstructors(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)[0];
        var ps = ctor.GetParameters();
        var args = new object[ps.Length];
        bool allOk = true;
        for (int i = 0; i < ps.Length; i++)
        {
            var pt = ps[i].ParameterType;
            Log("  dep[" + i + "] " + pt.FullName);
            try
            {
                var g = getOne.MakeGenericMethod(pt);
                args[i] = g.Invoke(null, new object[] { kernel, iparamArr });
                Log("      -> resolved: " + (args[i] != null ? args[i].GetType().Name : "NULL"));
            }
            catch (Exception ex)
            {
                Log("      -> FAILED: " + Root(ex));
                allOk = false;
            }
        }

        Log("");
        Log("=========== construct local DriverManager ===========");
        if (!allOk) { Log("  skip (deps missing)"); Log("[done]"); return 0; }
        object dm = null;
        try { dm = ctor.Invoke(args); Log("  OK -> " + dm.GetType().FullName); }
        catch (Exception ex) { Log("  FAILED: " + Root(ex)); Log("[done]"); return 0; }

        Log("");
        Log("=========== Ping() local DriverManager ===========");
        try { dmType.GetMethod("Ping").Invoke(dm, null); Log("  ★ Ping OK"); }
        catch (Exception ex) { Log("  Ping FAILED: " + Root(ex)); }

        Log("");
        Log("=========== GetObjects() ===========");
        try
        {
            var objs = dmType.GetMethod("GetObjects", Type.EmptyTypes).Invoke(dm, null) as System.Collections.ICollection;
            Log("  count = " + (objs != null ? objs.Count : -1));
        }
        catch (Exception ex) { Log("  FAILED: " + Root(ex)); }

        Log("[done]");
        return 0;
    }
}

public class DmCtorMain
{
    public static int Main(string[] args)
    {
        DmCtorProbe.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return DmCtorProbe.Run();
    }
}


