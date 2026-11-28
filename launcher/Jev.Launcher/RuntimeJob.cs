using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace Jev.Launcher;

internal sealed class RuntimeJob : IDisposable
{
 private const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE=0x00002000;
 private const int ExtendedLimitInformation=9;
 private readonly SafeFileHandle _job;
 private int? _attachedPid;

 public RuntimeJob()
 {
  var handle=CreateJobObjectW(IntPtr.Zero,null);
  if(handle==IntPtr.Zero||handle==new IntPtr(-1))throw new Win32Exception(Marshal.GetLastWin32Error(),"无法建立JEV桌面运行时保护。");
  _job=new SafeFileHandle(handle,true);
  var info=new JobObjectExtendedLimitInformation();
  info.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
  var size=Marshal.SizeOf<JobObjectExtendedLimitInformation>();
  var pointer=Marshal.AllocHGlobal(size);
  try
  {
   Marshal.StructureToPtr(info,pointer,false);
   if(!SetInformationJobObject(_job.DangerousGetHandle(),ExtendedLimitInformation,pointer,(uint)size))
    throw new Win32Exception(Marshal.GetLastWin32Error(),"无法配置JEV桌面运行时保护。");
  }
  finally{Marshal.FreeHGlobal(pointer);}
 }

 public void Attach(int pid)
 {
  if(_attachedPid==pid)return;
  using var process=Process.GetProcessById(pid);
  if(process.HasExited)throw new InvalidOperationException("JEV运行时已退出，无法建立主程序生命周期绑定。");
  if(!AssignProcessToJobObject(_job.DangerousGetHandle(),process.Handle))
  {
   var error=Marshal.GetLastWin32Error();
   if(!IsProcessInJob(process.Handle,_job.DangerousGetHandle(),out var alreadyAssigned)||!alreadyAssigned)
    throw new Win32Exception(error,"无法将JEV运行时绑定到主程序；已阻止假退出状态。");
  }
  _attachedPid=pid;
 }

 public void ObserveStopped()=>_attachedPid=null;
 public void Dispose()=>_job.Dispose();

 [StructLayout(LayoutKind.Sequential)]
 private struct JobObjectBasicLimitInformation
 {
  public long PerProcessUserTimeLimit;
  public long PerJobUserTimeLimit;
  public uint LimitFlags;
  public UIntPtr MinimumWorkingSetSize;
  public UIntPtr MaximumWorkingSetSize;
  public uint ActiveProcessLimit;
  public UIntPtr Affinity;
  public uint PriorityClass;
  public uint SchedulingClass;
 }

 [StructLayout(LayoutKind.Sequential)]
 private struct IoCounters
 {
  public ulong ReadOperationCount;
  public ulong WriteOperationCount;
  public ulong OtherOperationCount;
  public ulong ReadTransferCount;
  public ulong WriteTransferCount;
  public ulong OtherTransferCount;
 }

 [StructLayout(LayoutKind.Sequential)]
 private struct JobObjectExtendedLimitInformation
 {
  public JobObjectBasicLimitInformation BasicLimitInformation;
  public IoCounters IoInfo;
  public UIntPtr ProcessMemoryLimit;
  public UIntPtr JobMemoryLimit;
  public UIntPtr PeakProcessMemoryUsed;
  public UIntPtr PeakJobMemoryUsed;
 }

 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
 private static extern IntPtr CreateJobObjectW(IntPtr jobAttributes,string? name);
 [DllImport("kernel32.dll",SetLastError=true)]
 private static extern bool SetInformationJobObject(IntPtr job,int informationClass,IntPtr information,uint length);
 [DllImport("kernel32.dll",SetLastError=true)]
 private static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
 [DllImport("kernel32.dll",SetLastError=true)]
 private static extern bool IsProcessInJob(IntPtr process,IntPtr job,out bool result);
}
