// probe_dm.cs - can we inject our own IDriverManager / build adapters locally?
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class DmProbe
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
    static Type T(string full)
    {
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
        { var x = a.GetType(full); if (x != null) return x; }
        return null;
    }

    public static int Run()
    {
        const BindingFlags ALL = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;

        Log("=========== DriverManagerHelper ===========");
        var h = T("Tecan.Core.DriverLoading.DriverManagerHelper");
        if (h == null) { Log("  NOT FOUND"); }
        else
        {
            Log("  " + h.FullName + "  abstract=" + h.IsAbstract + " static=" + (h.IsAbstract && h.IsSealed));
            foreach (var p in h.GetProperties(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic))
                Log("  static prop: " + p.PropertyType.Name + " " + p.Name +
                    "  set=" + (p.GetSetMethod(true) != null));
            foreach (var f in h.GetFields(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic))
                Log("  static field: " + f.FieldType.Name + " " + f.Name + "  readonly=" + f.IsInitOnly);
            foreach (var m in h.GetMethods(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
            {
                if (m.Name.StartsWith("get_") || m.Name.StartsWith("set_")) continue;
                Log("  static m: " + m.ReturnType.Name + " " + m.Name + "(" +
                    string.Join(",", m.GetParameters().Select(x => x.ParameterType.Name)) + ")");
            }
        }

        Log("");
        Log("=========== IDriverManager impls ===========");
        var idm = T("Tecan.CommonComponents.DriverLoading.IDriverManager");
        Log("  IDriverManager = " + (idm != null ? idm.FullName : "NOT FOUND"));
        if (idm != null)
        {
            foreach (var m in idm.GetMethods())
                Log("    " + m.ReturnType.Name + " " + m.Name + "(" +
                    string.Join(",", m.GetParameters().Select(x => x.ParameterType.Name)) + ")");
        }
        Log("  --- concrete implementors ---");
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
        {
            var n = a.GetName().Name;
            if (!n.StartsWith("Tecan")) continue;
            Type[] ts; try { ts = a.GetTypes(); } catch { continue; }
            foreach (var t in ts)
            {
                if (!t.IsClass || t.IsAbstract || t.IsInterface) continue;
                if (idm != null && idm.IsAssignableFrom(t))
                    Log("    " + n + " :: " + t.FullName);
            }
        }

        Log("");
        Log("=========== World private methods around adapters ===========");
        var wt = T("Tecan.Core.Simulator.World.World");
        foreach (var m in wt.GetMethods(BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
        {
            if (m.Name.IndexOf("Adapter", StringComparison.OrdinalIgnoreCase) < 0 &&
                m.Name.IndexOf("Initialize", StringComparison.OrdinalIgnoreCase) < 0) continue;
            Log("  " + (m.IsStatic ? "static " : "") + m.ReturnType.Name + " " + m.Name +
                "(" + string.Join(",", m.GetParameters().Select(x => x.ParameterType.Name)) + ")");
        }

        Log("");
        Log("=========== CidRepresentationsAdapter (what RequestAdapters builds) ===========");
        var cra = T("Tecan.Core.Simulator.World.CidRepresentationsAdapter");
        if (cra == null)
        {
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (a.GetName().Name != "Tecan.Core.Simulator.World") continue;
                Type[] ts; try { ts = a.GetTypes(); } catch { continue; }
                foreach (var t in ts)
                    if (t.Name.Contains("Adapter")) Log("  candidate: " + t.FullName);
            }
        }
        else
        {
            Log("  " + cra.FullName);
            foreach (var c in cra.GetConstructors(ALL))
                Log("    ctor(" + string.Join(",", c.GetParameters().Select(x => x.ParameterType.Name)) + ")");
        }
        Log("[done]");
        return 0;
    }
}

public class DmMain
{
    public static int Main(string[] args)
    {
        DmProbe.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return DmProbe.Run();
    }
}
