// probe_kernel.cs - standalone attempt to run Tecan simulator World
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class TecanProbe
{
    static List<string> _dirs = new List<string>();
    static Assembly _loadedNinject;

    public static void Setup(string coreDir)
    {
        _dirs.Add(Path.Combine(coreDir, "Recent", "dll"));
        _dirs.Add(Path.Combine(coreDir, "Recent"));
        _dirs.Add(coreDir);
        _dirs.Add(@"C:\Program Files (x86)\Tecan\FluentControl");

        AppDomain.CurrentDomain.AssemblyResolve += OnResolve;

        // preload everything
        int n = 0;
        foreach (var d in _dirs)
        {
            if (!Directory.Exists(d)) continue;
            foreach (var f in Directory.GetFiles(d, "*.dll"))
            {
                try { Assembly.LoadFrom(f); n++; } catch { }
            }
        }
        Log("[1] preloaded assemblies = " + n);
    }

    static Assembly OnResolve(object sender, ResolveEventArgs e)
    {
        try
        {
            var an = new AssemblyName(e.Name);
            // version-loose: return already-loaded assembly with same simple name
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (a.GetName().Name == an.Name) return a;
            }
            foreach (var d in _dirs)
            {
                if (!Directory.Exists(d)) continue;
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
        {
            var x = a.GetType(full);
            if (x != null) return x;
        }
        return null;
    }

    public static int Run()
    {
        var skType = T("Ninject.StandardKernel");
        if (skType == null) { Log("[!] no StandardKernel"); return 1; }
        Log("[2] StandardKernel = " + skType.Assembly.GetName().Version);

        var ininjectModule = T("Ninject.Modules.INinjectModule");
        Log("[3] INinjectModule = " + (ininjectModule != null));

        string[] moduleNames = {
            "Tecan.Core.Simulation.Infrastructure.SimulationSharedNinjectModule",
            "Tecan.Core.Logging.Infrastructure.StandardSharedModule",
            "Tecan.Core.Instrument.Shared.DI.InstrumentSharedNinjectModule",
            "Tecan.Core.Instrument.Devices.DI.SharedNinjectModule",
            "Tecan.Core.Instrument.Devices.Infrastructure.MoveNinjectModule",
            "Tecan.Core.Instrument.Devices.Infrastructure.ProfileGeneratorNinjectModule",
            "Tecan.CommonComponents.DI.CommonComponentsNinjectModule"
        };
        var mods = new List<object>();
        foreach (var mn in moduleNames)
        {
            var mt = T(mn);
            if (mt == null) { Log("    module MISSING: " + mn); continue; }
            try
            {
                var m = Activator.CreateInstance(mt);
                mods.Add(m);
                Log("    module OK: " + mt.Name);
            }
            catch (Exception ex)
            {
                Log("    module FAIL " + mt.Name + " : " + Root(ex));
            }
        }

        Log("[4] building kernel with " + mods.Count + " module(s)");
        object kernel = null;
        try
        {
            var arr = Array.CreateInstance(ininjectModule, mods.Count);
            for (int i = 0; i < mods.Count; i++) arr.SetValue(mods[i], i);
            var ctor = skType.GetConstructors()
                .FirstOrDefault(c => c.GetParameters().Length == 1 &&
                                     c.GetParameters()[0].ParameterType.IsArray);
            kernel = ctor.Invoke(new object[] { arr });
            Log("    kernel built OK");
        }
        catch (Exception ex)
        {
            Log("    kernel build FAILED: " + Root(ex));
            return 1;
        }

        // set static locator
        var loc = T("Tecan.CommonComponents.DriverLoading.ResolutionRootLocator");
        var prop = loc.GetProperty("ResolutionRoot",
            BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        try
        {
            prop.SetValue(null, kernel, null);
            var cur = prop.GetValue(null, null);
            Log("[5] ResolutionRoot set -> " + (cur != null ? cur.GetType().FullName : "NULL"));
        }
        catch (Exception ex) { Log("[5] set locator FAILED: " + Root(ex)); }

        // construct World
        var wt = T("Tecan.Core.Simulator.World.World");
        Log("[6] new World() ...");
        object world = null;
        try
        {
            world = Activator.CreateInstance(wt);
            Log("    OK");
        }
        catch (Exception ex)
        {
            Log("    FAILED: " + Root(ex));
            Log("    --- trace ---");
            Log(ex.ToString().Split('\n').Take(20).Aggregate("", (a, b) => a + b.Trim() + " | "));
            return 1;
        }

        Log("[7] World.Initialize() ...");
        try
        {
            wt.GetMethod("Initialize").Invoke(world, null);
            Log("    OK");
        }
        catch (Exception ex)
        {
            Log("    FAILED: " + Root(ex));
            Log("    --- trace ---");
            Log(ex.ToString().Split('\n').Take(20).Aggregate("", (a, b) => a + b.Trim() + " | "));
        }

        Log("[8] GetWorldObjects() ...");
        try
        {
            var objs = (System.Collections.IDictionary)wt.GetMethod("GetWorldObjects").Invoke(world, null);
            Log("    count = " + objs.Count);
            int i = 0;
            foreach (var k in objs.Keys)
            {
                if (i++ >= 8) break;
                Log("      " + k + " -> " + objs[k].GetType().FullName);
            }
        }
        catch (Exception ex) { Log("    FAILED: " + Root(ex)); }

        Log("[9] StartRecording / StopRecording ...");
        try
        {
            wt.GetMethod("StartRecording").Invoke(world, null);
            Log("    started OK");
            wt.GetMethod("StopRecording").Invoke(world, null);
            Log("    stopped OK");
        }
        catch (Exception ex) { Log("    FAILED: " + Root(ex)); }

        Log("[done]");
        return 0;
    }

    static string Root(Exception ex)
    {
        var e = ex;
        while (e.InnerException != null) e = e.InnerException;
        return e.GetType().Name + ": " + e.Message.Replace("\r", " ").Replace("\n", " ");
    }
}

public class ProbeMain
{
    public static int Main(string[] args)
    {
        TecanProbe.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return TecanProbe.Run();
    }
}
