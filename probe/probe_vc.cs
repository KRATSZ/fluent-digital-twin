// probe_vc.cs - 找 IVariableContainer 实现并手动绑定，继续解锁 Worklist 解析器
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;

public class Vc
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

    static string Root(Exception ex)
    {
        var e = ex; int g = 0;
        while (e.InnerException != null && g++ < 8) e = e.InnerException;
        try { return e.GetType().FullName + ": " + (e.Message ?? "").Replace("\r", " ").Replace("\n", " "); }
        catch { return "?"; }
    }

    public static int Run(string gwlPath)
    {
        Type ivc = T("Tecan.Core.VariableHandling.IVariableContainer");
        if (ivc == null)
        {
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type[] ts0; try { ts0 = a.GetTypes(); } catch { continue; }
                foreach (var t0 in ts0)
                    if (t0.IsInterface && t0.Name == "IVariableContainer") { ivc = t0; break; }
                if (ivc != null) break;
            }
        }
        if (ivc == null)
        {
            Log("IVariableContainer 未找到，列出所有含 VariableContainer 的类型：");
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                var n = a.GetName().Name;
                if (!n.StartsWith("Tecan")) continue;
                Type[] ts; try { ts = a.GetTypes(); } catch { continue; }
                foreach (var t in ts)
                    if (t.Name.Contains("VariableContainer")) Log("  " + n + " :: " + t.FullName);
            }
            return 1;
        }
        Log("IVariableContainer = " + ivc.FullName);

        Log("");
        Log("=========== 实现类 ===========");
        var impls = new List<Type>();
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
        {
            var n = a.GetName().Name;
            if (!n.StartsWith("Tecan")) continue;
            Type[] ts; try { ts = a.GetTypes(); } catch { continue; }
            foreach (var t in ts)
            {
                if (!t.IsClass || t.IsAbstract) continue;
                if (ivc.IsAssignableFrom(t)) { impls.Add(t); Log("  " + n + " :: " + t.FullName); }
            }
        }

        Log("");
        Log("=========== 用实现类绑定并重试 ===========");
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
        Log("  kernel OK, modules = " + insts.Count);

        // 手动绑定 IVariableContainer -> 第一个可构造的实现
        object vcInstance = null;
        foreach (var t in impls)
        {
            foreach (var c in t.GetConstructors())
            {
                try
                {
                    var a2 = c.GetParameters()
                        .Select(p => p.ParameterType.IsValueType ? Activator.CreateInstance(p.ParameterType) : null)
                        .ToArray();
                    vcInstance = c.Invoke(a2);
                    Log("  实例化 " + t.Name + " 成功");
                    break;
                }
                catch { }
            }
            if (vcInstance != null) break;
        }

        if (vcInstance == null)
        {
            Log("  没有可用实现，尝试 ToConstant 绑定用 Moq 风格空对象");
            return 0;
        }

        // kernel.Bind(typeof(IVariableContainer)).ToConstant(vcInstance)
        try
        {
            MethodInfo bindM = null;
            foreach (var m in skType.GetMethods())
            {
                if (m.Name != "Bind") continue;
                var pp = m.GetParameters();
                if (pp.Length != 1) continue;
                if (pp[0].ParameterType != typeof(Type)) continue;
                bindM = m; break;
            }
            if (bindM == null) { Log("  找不到 Bind(Type) 重载"); }
            else
            {
                object bindingTo = bindM.Invoke(kernel, new object[] { ivc });
                Log("  绑定语法制服类型: " + bindingTo.GetType().FullName);
                MethodInfo toConst = null;
                foreach (var m in bindingTo.GetType().GetMethods())
                {
                    if (m.Name != "ToConstant") continue;
                    if (m.GetParameters().Length != 1) continue;
                    toConst = m; break;
                }
                if (toConst == null)
                {
                    Log("  ToConstant 方法名清单: " +
                        string.Join(", ", bindingTo.GetType().GetMethods()
                            .Where(m => m.Name.StartsWith("To"))
                            .Select(m => m.Name).Distinct().Take(12).ToArray()));
                }
                else
                {
                    toConst.Invoke(bindingTo, new object[] { vcInstance });
                    Log("  已绑定 IVariableContainer -> " + vcInstance.GetType().Name);
                }
            }
        }
        catch (Exception ex) { Log("  绑定失败: " + Root(ex)); }

        // 再取 ISystemInformationProvider
        var sip = T("Tecan.Core.Pipetting.Worklist.Shared.Interfaces.ISystemInformationProvider");
        try
        {
            var extType = T("Ninject.ResolutionExtensions");
            var getM = extType.GetMethods().First(m => m.Name == "Get" && m.IsGenericMethod
                && m.GetGenericArguments().Length == 1 && m.GetParameters().Length == 2);
            var iparamArr = Array.CreateInstance(T("Ninject.Parameters.IParameter"), 0);
            var sysInfo = getM.MakeGenericMethod(sip).Invoke(null, new object[] { kernel, iparamArr });
            Log("  ✅ ISystemInformationProvider = " + sysInfo.GetType().Name);

            // 构造 Worklist
            var wlType = T("Tecan.Core.Worklist.Parser.Worklist");
            var ctor = wlType.GetConstructors().First(c => c.GetParameters().Length == 3);
            var aidType = ctor.GetParameters()[1].ParameterType;
            var aid = Activator.CreateInstance(aidType, new object[] { "USB:TECAN,MYRIUS,19905/LIHA:1" });
            Log("");
            Log("=========== 解析 " + Path.GetFileName(gwlPath) + " ===========");
            var wl = ctor.Invoke(new object[] { gwlPath, aid, sysInfo });
            Log("  ✅ 构造成功");
            var rqProp = wlType.GetProperty("RecordQueue");
            var rq = rqProp.GetValue(wl) as IEnumerable;
            int n = 0;
            if (rq != null) foreach (var x in rq) { n++; if (n <= 8) Log("    记录 " + n + ": " + x); if (n > 300) break; }
            Log("  记录总数 = " + n);
        }
        catch (Exception ex)
        {
            Log("  ❌ " + Root(ex));
            var full = ex.ToString();
            foreach (var line in full.Split('\n').Where(l => l.Contains("at ") || l.Contains("Request for")).Take(10))
                Log("      " + line.Trim());
        }

        Log("[done]");
        return 0;
    }
}

public class VcMain
{
    public static int Main(string[] args)
    {
        Vc.Setup(@"C:\Program Files (x86)\Common Files\Tecan\Core");
        return Vc.Run(args.Length > 0 ? args[0] : @"D:\RE\fluentai-ot\out\mcp_demo.gwl");
    }
}


