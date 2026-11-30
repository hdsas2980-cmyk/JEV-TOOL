using System.Runtime.InteropServices;

namespace Jev.Bootstrap;

public sealed class SilentProgress:IProgressSink{public void Report(string text,int percent){} public void Dispose(){}}

public interface IProgressSink:IDisposable{void Report(string text,int percent);}

public sealed class BootstrapProgress:IProgressSink
{
 private readonly Thread _thread;private readonly ManualResetEventSlim _ready=new();private IntPtr _window,_label,_bar;private WndProc? _proc;
 public BootstrapProgress(){_thread=new Thread(Run){IsBackground=true,Name="JEV Bootstrap UI"};_thread.SetApartmentState(ApartmentState.STA);_thread.Start();_ready.Wait();}
 public void Report(string text,int percent){if(_label!=IntPtr.Zero)SetWindowTextW(_label,text);if(_bar!=IntPtr.Zero)SendMessageW(_bar,0x0402,(IntPtr)Math.Clamp(percent,0,100),IntPtr.Zero);}
 public void Dispose(){if(_window!=IntPtr.Zero)PostMessageW(_window,0x0010,IntPtr.Zero,IntPtr.Zero);_thread.Join(3000);_ready.Dispose();}
 private void Run()
 {
  InitCommonControls();_proc=WindowProc;var cls="JevBootstrapProgress"+Environment.ProcessId;
  var wc=new WNDCLASS{lpfnWndProc=Marshal.GetFunctionPointerForDelegate(_proc),hInstance=GetModuleHandleW(null),hCursor=LoadCursorW(IntPtr.Zero,(IntPtr)32512),hbrBackground=(IntPtr)6,lpszClassName=cls};RegisterClassW(ref wc);
  var width=500;var height=150;var x=(GetSystemMetrics(0)-width)/2;var y=(GetSystemMetrics(1)-height)/2;
  _window=CreateWindowExW(0,cls,"JEV 首次部署与更新",0x00C80000,x,y,width,height,IntPtr.Zero,IntPtr.Zero,wc.hInstance,IntPtr.Zero);
  _label=CreateWindowExW(0,"STATIC","正在准备 JEV…",0x50000000,24,24,440,34,_window,IntPtr.Zero,wc.hInstance,IntPtr.Zero);
  _bar=CreateWindowExW(0,"msctls_progress32","",0x50000001,24,72,440,22,_window,IntPtr.Zero,wc.hInstance,IntPtr.Zero);
  ShowWindow(_window,5);UpdateWindow(_window);_ready.Set();while(GetMessageW(out var msg,IntPtr.Zero,0,0)>0){TranslateMessage(ref msg);DispatchMessageW(ref msg);}
 }
 private IntPtr WindowProc(IntPtr hwnd,uint message,IntPtr w,IntPtr l){if(message==0x0010){DestroyWindow(hwnd);return IntPtr.Zero;}if(message==0x0002){PostQuitMessage(0);return IntPtr.Zero;}return DefWindowProcW(hwnd,message,w,l);}
 [UnmanagedFunctionPointer(CallingConvention.Winapi)]private delegate IntPtr WndProc(IntPtr h,uint m,IntPtr w,IntPtr l);
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]private struct WNDCLASS{public uint style;public IntPtr lpfnWndProc;public int cbClsExtra,cbWndExtra;public IntPtr hInstance,hIcon,hCursor,hbrBackground;public string? lpszMenuName,lpszClassName;}
 [StructLayout(LayoutKind.Sequential)]private struct MSG{public IntPtr hwnd;public uint message;public UIntPtr wParam;public IntPtr lParam;public uint time;public int x,y;}
 [DllImport("comctl32.dll")]private static extern void InitCommonControls();
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]private static extern IntPtr GetModuleHandleW(string? name);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern ushort RegisterClassW(ref WNDCLASS value);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern IntPtr CreateWindowExW(uint ex,string cls,string title,uint style,int x,int y,int width,int height,IntPtr parent,IntPtr menu,IntPtr instance,IntPtr param);
 [DllImport("user32.dll")]private static extern bool ShowWindow(IntPtr h,int cmd);
 [DllImport("user32.dll")]private static extern bool UpdateWindow(IntPtr h);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern bool SetWindowTextW(IntPtr h,string value);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern IntPtr SendMessageW(IntPtr h,uint msg,IntPtr w,IntPtr l);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern bool PostMessageW(IntPtr h,uint msg,IntPtr w,IntPtr l);
 [DllImport("user32.dll")]private static extern bool DestroyWindow(IntPtr h);
 [DllImport("user32.dll")]private static extern int GetMessageW(out MSG msg,IntPtr h,uint min,uint max);
 [DllImport("user32.dll")]private static extern bool TranslateMessage(ref MSG msg);
 [DllImport("user32.dll")]private static extern IntPtr DispatchMessageW(ref MSG msg);
 [DllImport("user32.dll")]private static extern IntPtr DefWindowProcW(IntPtr h,uint m,IntPtr w,IntPtr l);
 [DllImport("user32.dll")]private static extern void PostQuitMessage(int code);
 [DllImport("user32.dll")]private static extern int GetSystemMetrics(int index);
 [DllImport("user32.dll")]private static extern IntPtr LoadCursorW(IntPtr instance,IntPtr name);
}
