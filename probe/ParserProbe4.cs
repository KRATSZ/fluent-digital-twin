using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;

// 用厂商的 Tecan.Core.Worklist.Parser 解析我们的 .gwl。
// 卡点：Worklist.Read 需要 IWorklistEngineParameters / ISystemInformationProvider（成员几十个）。
// 这里用 Reflection.Emit 造"万能空实现"（.NET 4.0 没有 DispatchProxy）。
public static class Def
{
    [ThreadStatic] static int _depth;

    public static object Make(Type t)
    {
        // 接口一律返回 null：递归造桩会让 Read 直接崩（异常都打印不出来），
        // 这里退回最小实现，用异常本身说明"墙在哪"。
        if (t.IsInterface && t != typeof(void)) return null;
        if (t == typeof(void)) return null;
        if (t == typeof(string)) return "";
        if (t == typeof(bool)) return false;
        if (t == typeof(int)) return 0;
        if (t == typeof(uint)) return 0u;
        if (t == typeof(byte)) return (byte)0;
        if (t == typeof(double)) return 0.0;
        if (t.IsArray) return Array.CreateInstance(t.GetElementType(), 0);
        if (t.IsGenericType)
        {
            var d = t.GetGenericTypeDefinition();
            if (d == typeof(List<>) || d == typeof(IList<>) || d == typeof(ICollection<>) || d == typeof(IEnumerable<>))
                return Activator.CreateInstance(typeof(List<>).MakeGenericType(t.GetGenericArguments()[0]));
            if (d == typeof(Dictionary<,>) || d == typeof(IDictionary<,>))
                return Activator.CreateInstance(typeof(Dictionary<,>).MakeGenericType(t.GetGenericArguments()));
        }
        return t.IsValueType ? Activator.CreateInstance(t) : null;
    }

    static object _kernel;
    public static object MakeKernel()
    {
        if (_kernel != null) return _kernel;
        var t = Type.GetType("Ninject.StandardKernel, Ninject");
        if (t == null)
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
                if (a.GetName().Name == "Ninject") { t = a.GetType("Ninject.StandardKernel"); break; }
        if (t == null) return null;
        _kernel = Activator.CreateInstance(t);
        return _kernel;
    }
}

public static class ProxyGen
{
    static int _n;
    static readonly AssemblyBuilder AB = AppDomain.CurrentDomain.DefineDynamicAssembly(
        new AssemblyName("AnyProxies"), AssemblyBuilderAccess.Run);
    static readonly ModuleBuilder MB = AB.DefineDynamicModule("AnyProxies");
    public static object Extra;

    public static object Create(Type iface) { return Create(iface, null); }

    // extra：额外实现的接口（例如 Ninject.IResolutionRoot），其成员全部转发给 extraTarget
    public static object Create(Type iface, Type extra, object extraTarget = null)
    {
        var ifs = extra == null ? new[] { iface } : new[] { iface, extra };
        var tb = MB.DefineType("P" + (_n++), TypeAttributes.Public | TypeAttributes.Class,
                               typeof(object), ifs);
        var makeM = typeof(Def).GetMethod("Make");

        foreach (var m in iface.GetMethods())
        {
            var mb = tb.DefineMethod(m.Name,
                MethodAttributes.Public | MethodAttributes.Virtual | MethodAttributes.HideBySig |
                MethodAttributes.NewSlot | MethodAttributes.Final,
                m.ReturnType, m.GetParameters().Select(p => p.ParameterType).ToArray());
            var il = mb.GetILGenerator();
            if (m.ReturnType == typeof(void)) { il.Emit(OpCodes.Ret); }
            else
            {
                il.Emit(OpCodes.Ldtoken, m.ReturnType);
                il.Emit(OpCodes.Call, typeof(Type).GetMethod("GetTypeFromHandle"));
                il.Emit(OpCodes.Call, makeM);
                if (m.ReturnType.IsValueType) il.Emit(OpCodes.Unbox_Any, m.ReturnType);
                else il.Emit(OpCodes.Castclass, m.ReturnType);
                il.Emit(OpCodes.Ret);
            }
            tb.DefineMethodOverride(mb, m);
        }
        if (extra != null)
        {
            var field = typeof(ProxyGen).GetField("Extra", BindingFlags.Public | BindingFlags.Static);
            foreach (var m in extra.GetMethods())
            {
                var mb2 = tb.DefineMethod(m.Name,
                    MethodAttributes.Public | MethodAttributes.Virtual | MethodAttributes.HideBySig |
                    MethodAttributes.NewSlot | MethodAttributes.Final,
                    m.ReturnType, m.GetParameters().Select(p => p.ParameterType).ToArray());
                var il = mb2.GetILGenerator();
                il.Emit(OpCodes.Ldsfld, field);
                il.Emit(OpCodes.Castclass, extra);
                for (int i = 0; i < m.GetParameters().Length; i++) il.Emit(OpCodes.Ldarg, i + 1);
                il.Emit(OpCodes.Callvirt, m);
                il.Emit(OpCodes.Ret);
                tb.DefineMethodOverride(mb2, m);
            }
        }
        foreach (var p in iface.GetProperties())
        {
            var acc = p.GetGetMethod() != null ? p.GetGetMethod() : p.GetSetMethod();
            if (acc != null) { /* 访问器已作为方法处理 */ }
        }
        return Activator.CreateInstance(tb.CreateType());
    }
}

class ParserProbe4
{
    static string DIR = @"C:\Program Files (x86)\Common Files\Tecan\Core\Recent";
    // 解析器还会拉别的 Tecan 程序集，按顺序找
    static readonly string[] DIRS = {
        DIR,
        @"C:\Program Files (x86)\Common Files\Tecan\Core",
        @"C:\Program Files (x86)\Tecan\FluentControl",
        @"C:\Program Files (x86)\Common Files\Tecan\FluentSetup\Recent",
    };
    static Assembly Res(object s, ResolveEventArgs e)
    {
        var n = new AssemblyName(e.Name).Name + ".dll";
        foreach (var d in DIRS)
        {
            var p = Path.Combine(d, n);
            if (File.Exists(p)) return Assembly.LoadFrom(p);
        }
        return null;
    }

    static int Main(string[] argv)
    {
        AppDomain.CurrentDomain.AssemblyResolve += Res;
        foreach (var dir in DIRS)
        {
            if (!Directory.Exists(dir)) continue;
            foreach (var d in Directory.GetFiles(dir, "*.dll")) { try { Assembly.LoadFrom(d); } catch { } }
        }
        if (argv.Length < 1) { Console.WriteLine("usage: ParserProbe4.exe <file.gwl>"); return 2; }
        var path = Path.GetFullPath(argv[0]);
        if (!File.Exists(path)) { Console.WriteLine("no file: " + path); return 2; }
        Console.WriteLine("file = " + path);

        Type wt = null;
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies()) { wt = a.GetType("Tecan.Core.Worklist.Parser.Worklist"); if (wt != null) break; }
        if (wt == null) { Console.WriteLine("Worklist 没找到"); return 2; }

        var ctor = wt.GetConstructors().First(c => c.GetParameters().Length == 3);
        var cp = ctor.GetParameters();
        object dev = Activator.CreateInstance(cp[1].ParameterType);
        object sys = ProxyGen.Create(cp[2].ParameterType);
        object wl;
        try { wl = ctor.Invoke(new object[] { path, dev, sys }); Console.WriteLine("ctor OK"); }
        catch (Exception ex) { Console.WriteLine("ctor FAIL: " + (ex.InnerException ?? ex).Message); return 3; }

        var read = wt.GetMethods().First(m => m.Name == "Read");
        var rp = read.GetParameters();
        object prm = ProxyGen.Create(rp[0].ParameterType);
        int nErr = 0;
        Action<int, int, string> cb = (a, b, s) => { nErr++; if (nErr <= 40) Console.WriteLine("  [cb] " + a + " " + b + " " + s); };
        try
        {
            read.Invoke(wl, new object[] { prm, cb });
            Console.WriteLine("Read 无异常");
        }
        catch (Exception ex)
        {
            var e = ex.InnerException ?? ex;
            Console.WriteLine("Read 抛: " + e.GetType().Name + ": " + e.Message);
            var st = e.StackTrace ?? "";
            foreach (var l in st.Split('\n').Take(6)) Console.WriteLine("      " + l.Trim());
        }
        Console.WriteLine("callback 次数 = " + nErr);

        var q = wt.GetProperty("RecordQueue");
        if (q != null)
        {
            var qv = q.GetValue(wl) as IEnumerable;
            int n = 0;
            if (qv != null) foreach (var r in qv)
            {
                n++;
                if (n <= 30) Console.WriteLine("   " + (r == null ? "null" : r.GetType().Name + " : " + r.ToString()));
            }
            Console.WriteLine("RecordQueue.Count = " + n);
        }
        return 0;
    }
}
