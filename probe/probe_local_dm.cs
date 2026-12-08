// probe_local_dm.cs - try local DriverManager instead of remoting proxy
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class LocalDmProbe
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
        var e = ex; while (e.InnerException != null) e = e.InnerException;
        return e.GetType().Name + ": " + e.Message.Replace("\r", " ").Replace("\n", " ");
    }

    public static int Run()
    {
        Log("=========== local DriverManager ===========");
        var dmType = T("Tecan.Core.DriverLoading.DriverManager");
        if (dmType == null) { Log("  NOT FOUND"); return 1; }
        Log("  " + dmType.FullName + " abstract=" + dmType.IsAbstract);
        foreach (var c in dmType.GetConstructors(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))
            Log("    ctor(" + string.Join(",", c.GetParameters().Select(x => x.ParameterType.Name)) + ")");

        Log("");
        Log("=========== DriverManagerHelper.GetInstance behavior ===========");
        var hType = T("Tecan.Core.DriverLoading.DriverManagerHelper");
        var instField = hType.GetField("_instance", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        var cfgField = hType.GetField("DEFAULT_CONFIGURATION", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        var svcField = hType.GetField("DriverManagerServiceName", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        Log("  DEFAULT_CONFIGURATION = " + (cfgField != null ? Convert.ToString(cfgField.GetValue(null)) : "?"));
        Log("  DriverManagerServiceName = " + (svcField != null ? Convert.ToString(svcField.GetValue(null)) : "?"));
        Log("  _instance now = " + (instField.GetValue(null) != null ? "SET" : "NULL"));

        var getInstance3 = hType.GetMethod("GetInstance",
            BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic,
            null, new[] { typeof(string), typeof(DirectoryInfo), typeof(bool) }, null);
        Log("  GetInstance(string, DirectoryInfo, bool) = " + (getInstance3 != null));

        if (getInstance3 != null)
        {
            string cfg = Convert.ToString(cfgField.GetValue(null));
            var dir = new DirectoryInfo(Path.Combine(_core, "Recent"));
            foreach (var flag in new[] { false, true })
            {
                try
                {
                    Log("  calling GetInstance(cfg, dir, " + flag + ") ...");
                    var inst = getInstance3.Invoke(null, new object[] { cfg, dir, flag });
                    Log("    -> " + (inst != null ? inst.GetType().FullName : "NULL"));
                    if (inst != null)
                    {
                        var ping = inst.GetType().GetMethod("Ping", Type.EmptyTypes);
                        try { if (ping != null) { ping.Invoke(inst, null); Log("    Ping() OK"); } }
                        catch (Exception pe) { Log("    Ping() FAILED: " + Root(pe)); }
                        break;
                    }
                }
                catch (Exception ex) { Log("    FAILED: " + Root(ex)); }
            }
        }

        Log("");
        Log("=========== now try World with whatever instance we have ===========");
        var skType = T("Ninject.StandardKernel");
        var ininjectModule = T("Ninject.Modules.INinjectModule");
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
            var mt = T(mn); if (mt == null) continue;
            try { mods.Add(Activator.CreateInstance(mt)); } catch { }
        }
        var arr = Array.CreateInstance(ininjectModule, mods.Count);
        for (int i = 0; i < mods.Count; i++) arr.SetValue(mods[i], i);
        var ctor = skType.GetConstructors().First(c => c.GetParameters().Length == 1 && c.GetParameters()[0].ParameterType.IsArray);
        object kernel = ctor.Invoke(new object[] { arr });
        var loc = T("Tecan.CommonComponents.DriverLoading.ResolutionRootLocator");
        loc.GetProperty("ResolutionRoot", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)
           .SetValue(null, kernel, null);
        Log("  kernel injected");

        var wt = T("Tecan.Core.Simulator.World.World");
        object world = null;
        try { world = Activator.CreateInstance(wt); Log("  new World() OK"); }
        catch (Exception ex) { Log("  new World() FAILED: " + Root(ex)); return 1; }

        try
        {
            wt.GetMethod("Initialize").Invoke(world, null);
            Log("  ★ World.Initialize() OK");
        }
        catch (Exception ex)
        {
            Log("  World.Initialize() FAILED: " + Root(ex));
            var trace = ex.ToString();
            foreach (var line in trace.Split('\n').Where(l => l.Contains("at ")).Take(8))
                Log("      " + line.Trim());
        }

        try
        {
            var objs = (System.Collections.IDictionary)wt.GetMethod("GetWorldObjects").Invoke(world, null);
            Log("  WorldObjects count = " + objs.Count);
        }
        catch (Exception ex) { Log("  GetWorldObjects FAILED: " + Root(ex)); }

        Log("[done]");
        return 0;
    }
}

public class LocalDmMain
{
    public static int Main(string[] args)
    {
        LocalDmProbe.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return LocalDmProbe.Run();
    }
}
