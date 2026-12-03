using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
namespace Jev.Launcher;
public partial class App : System.Windows.Application
{
 private Mutex? _hostMutex; private bool _ownsHost;
 private Mutex? _mutex; private EventWaitHandle? _show; private bool _ownsMutex;
 protected override void OnStartup(StartupEventArgs e)
 {
  base.OnStartup(e);
  try {
   var options=LauncherArguments.Parse(e.Args,AppContext.BaseDirectory);var config=options.ConfigFile;
   var key=Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(config.ToUpperInvariant())))[..20];
   _mutex=new Mutex(true,"Local\\JevLauncher."+key,out _ownsMutex);
   _show=new EventWaitHandle(false,EventResetMode.AutoReset,"Local\\JevLauncher.Show."+key);
   if(!_ownsMutex){if(!options.StartHidden)_show.Set();Shutdown();return;}
   while(true){
    var conflicts=HostInstancePolicy.Discover();
    _hostMutex=new Mutex(false,HostInstancePolicy.MutexName);
    try{_ownsHost=_hostMutex.WaitOne(0);}catch(AbandonedMutexException){_ownsHost=true;}
    if(conflicts.Count==0&&_ownsHost)break;
    if(_ownsHost){_hostMutex.ReleaseMutex();_ownsHost=false;}_hostMutex.Dispose();_hostMutex=null;
    var dialog=new StartupConflictWindow(conflicts);dialog.ShowDialog();if(!dialog.Retry){Shutdown();return;}
   }
   var window=new MainWindow(new LauncherClient(File.Exists(config)?LauncherSettings.Load(config):LauncherSettings.Local(LauncherLocation.EntryDirectory(Environment.ProcessPath))),options.StartHidden,options.ConfigExplicit?config:null);MainWindow=window;window.Show();
   _=Task.Run(()=>{while(_show.WaitOne()) Dispatcher.Invoke(()=>window.RestoreWindow());});
  }catch(Exception error){MessageBox.Show(error.Message,"JEV",MessageBoxButton.OK,MessageBoxImage.Warning);Shutdown(1);}
 }
 protected override void OnExit(ExitEventArgs e){(MainWindow as MainWindow)?.ReleaseRuntimeOwnership();if(_ownsHost)_hostMutex?.ReleaseMutex();_hostMutex?.Dispose();if(_ownsMutex)_mutex?.ReleaseMutex();_mutex?.Dispose();base.OnExit(e);}
}
