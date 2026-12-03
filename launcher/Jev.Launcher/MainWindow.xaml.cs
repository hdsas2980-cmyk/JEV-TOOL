using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.NetworkInformation;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Forms=System.Windows.Forms;
namespace Jev.Launcher;
public partial class MainWindow : Window
{
 private readonly LauncherClient _client; private readonly Forms.NotifyIcon _tray;
 private readonly bool _startHidden; private readonly string? _startupConfig;
 private readonly Forms.ToolStripMenuItem _trayStart,_trayStop,_trayOpen;
 private readonly DispatcherTimer _timer; private readonly SemaphoreSlim _gate=new(1,1);
 private readonly RuntimeJob _runtimeJob=new();
 private readonly List<string> _events=new();
 private bool _busy,_exit,_trayHintShown; private JsonElement? _state; private string _status="unknown"; private DateTime? _checked;
 private InstalledInstance _instance;
 private InstalledInstance Instance=>_instance;
 public MainWindow(LauncherClient client,bool startHidden=false,string? startupConfig=null){
  _client=client;_instance=client.Settings.Instance!;_startHidden=startHidden;_startupConfig=startupConfig;InitializeComponent();
  CurrentVersion.Text=Instance.ReleaseId;EndpointText.Text=$"http://{Instance.Host}:{Instance.Port}";
  RuntimeType.Text=Instance.TestOnly?"开发环境":"本机安装";
  InstallPathText.Text=_client.Settings.InstallDirectory();DataPathText.Text=_client.Settings.DataDirectory();
  _tray=new Forms.NotifyIcon{Icon=System.Drawing.Icon.ExtractAssociatedIcon(Environment.ProcessPath!) ?? System.Drawing.SystemIcons.Application,Text="JEV · 状态待核对",Visible=true};
  var menu=new Forms.ContextMenuStrip();menu.Items.Add("打开控制台",null,(_,_)=>RestoreWindow());
  _trayOpen=(Forms.ToolStripMenuItem)menu.Items.Add("打开 JEV 工作台",null,(_,_)=>OpenWorkspace());
  menu.Items.Add(new Forms.ToolStripSeparator());
  _trayStart=(Forms.ToolStripMenuItem)menu.Items.Add("启动服务",null,async(_,_)=>await RunAction("start"));
  _trayStop=(Forms.ToolStripMenuItem)menu.Items.Add("停止服务",null,async(_,_)=>await ConfirmStop());
  menu.Items.Add(new Forms.ToolStripSeparator());menu.Items.Add("退出 JEV…",null,async(_,_)=>await ExitAsync());
  _tray.ContextMenuStrip=menu;_tray.DoubleClick+=(_,_)=>RestoreWindow();
  _timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(8)};_timer.Tick+=async(_,_)=>await RefreshAsync(false);_timer.Start();
  Deactivated+=(_,_)=>HideAllSecrets();RefreshStartupSetting();
  Loaded+=async(_,_)=>{if(_startHidden)HideToTray();await RefreshAsync(true);if(_startHidden)await StartServiceAtLogin();};UpdateButtons();
 }
 static string Text(JsonElement obj,string key,string fallback="—")=>obj.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.String?v.GetString()??fallback:fallback;
 static string Friendly(string s)=>s switch{"running"=>"运行中","starting"=>"启动中","stopping"=>"停止中","stopped"=>"已停止","drifted"=>"身份 / 配置异常","unmanaged"=>"实例被占用","port-conflict"=>"端口被占用",_=>"状态未知"};
 private void Notify(string text,bool error=false){Notice.Text=text;NoticeBorder.Background=new SolidColorBrush((Color)ColorConverter.ConvertFromString(error?"#FFF0E9":"#EAF4EF"));}
 private void Record(string text){var entry=$"{DateTime.Now:HH:mm:ss}  {text}";_events.Insert(0,entry);if(_events.Count>60)_events.RemoveAt(60);LastOperation.Text=entry;}
 private bool HasProcess=>_state is JsonElement s&&s.TryGetProperty("pid",out var pid)&&pid.ValueKind==JsonValueKind.Number;
 private void UpdateButtons(){
  StartButton.IsEnabled=!_busy&&_status=="stopped";
  StopButton.IsEnabled=!_busy&&(_status is "running" or "starting" or "stopping"||_status=="drifted"&&HasProcess);
  RestartButton.IsEnabled=!_busy&&_status=="running";OpenButton.IsEnabled=!_busy&&_status=="running";
  RefreshButton.IsEnabled=!_busy;ExitButton.IsEnabled=!_busy;
  var canAccept=_state is JsonElement state&&state.TryGetProperty("can_accept_configuration",out var accept)&&accept.GetBoolean();
  AcceptConfigurationButton.Visibility=canAccept?Visibility.Visible:Visibility.Collapsed;AcceptConfigurationButton.IsEnabled=!_busy&&!_settingsBusy&&!_dataBusy;
  _trayStart.Enabled=StartButton.IsEnabled;_trayStop.Enabled=StopButton.IsEnabled;_trayOpen.Enabled=OpenButton.IsEnabled;
 }
 private void UpdateState(){
  StatusText.Text=Friendly(_status);StatusBadge.Background=new SolidColorBrush((Color)ColorConverter.ConvertFromString(_status=="running"?"#DDF1E5":_status=="stopped"?"#EEF1EF":"#FFF0D9"));
  PidText.Text=HasProcess?$"进程 PID {_state!.Value.GetProperty("pid").GetInt32()}":_status=="stopped"?"当前实例未运行":"进程状态待核对";
  CheckedText.Text=_checked.HasValue?$"最后核对 {_checked.Value:HH:mm:ss}":"尚未核对";
  IdentityText.Text=$"{Instance.ContentHash}";
  EndpointText.Text=AccessUrl();CurrentVersion.Text=Instance.ReleaseId;RuntimeType.Text=Instance.TestOnly?"开发环境":"本机安装";
  _tray.Text=$"JEV · {Friendly(_status)} · {Instance.Port}";UpdateButtons();
 }
 private void SetUnknown(){_state=null;_status="unknown";UpdateState();}
 private async Task<ServiceSnapshot> ReadState(){
  var result=await _client.StatusAsync();
  {var p=result.GetProperty("profile");_instance=Instance with {Host=p.GetProperty("host").GetString()!,Port=p.GetProperty("port").GetInt32(),ReleaseId=p.GetProperty("release_id").GetString()!,ContentHash=p.GetProperty("content_hash").GetString()!,TestOnly=p.GetProperty("test_only").GetBoolean()};}
  _state=result;_status=Text(result,"status","unknown");
  var stoppedConfirmed=Text(result,"status")=="stopped"||(result.TryGetProperty("stopped_confirmed",out var stopped)&&stopped.GetBoolean());
  if(HasProcess)_runtimeJob.Attach(result.GetProperty("pid").GetInt32());else if(stoppedConfirmed)_runtimeJob.ObserveStopped();
  if(_status=="stopped"&&IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(x=>x.Port==Instance.Port))_status="port-conflict";
  _checked=DateTime.Now;UpdateState();
  if(_status=="port-conflict")Notify("配置端口已被其他监听占用。未换端口、未结束占用进程；请通过维护流程解决冲突。",true);
  else if(_status is "drifted" or "unmanaged")Notify(Text(result,"message"),true);
  return new ServiceSnapshot(_status,result.GetProperty("profile").GetProperty("revision").GetInt32(),HasProcess,stoppedConfirmed);
 }
 private async Task RefreshAsync(bool manual){
  if(_busy||!await _gate.WaitAsync(0))return;
  var previous=_status;
  try{await ReadState();if(MainScroll.Visibility==Visibility.Visible&&(_status is "running" or "stopped")&&(manual||previous!=_status))Notify(_status=="running"?"服务运行中。":"服务已停止。");}
  catch(Exception ex){SetUnknown();Notify("无法确认状态："+ex.Message,true);if(manual||previous!="unknown")Record("状态核对失败；控制操作已禁用。");}
  finally{_gate.Release();UpdateButtons();}
 }
 private async Task<bool> RunAction(string action){
  if(_busy)return false;
  _busy=true;UpdateButtons();Notify("正在等待状态核对完成，随后执行当前服务操作…");
  await _gate.WaitAsync();
  var label=action=="start"?"启动":action=="stop"?"停止":"重启";
  try{
   Notify($"正在{label}当前服务，请等待核对结果…");
   await ServiceLifecycle.RunAsync(action,ReadState,async(a,r)=>{
    if(a=="start"){HostInstancePolicy.RequireNoOtherProcesses();HostInstancePolicy.CheckPort(Instance.Port);}
    _status=a=="start"?"starting":"stopping";UpdateState();
    Notify($"正在{(a=="start"?"启动":"停止")}当前服务，请等待实际状态核对…");
    await _client.ControlAsync(a,r);
   });
   Record($"{label}完成 · {Friendly(_status)}");Notify($"当前服务{label}完成，实际状态已核对。");return true;
  }catch(Exception ex){SetUnknown();Record($"{label}未完成或状态待确认；未自动重试。");Notify(ex.Message+" 请刷新状态后再决定下一步。",true);return false;}
  finally{_busy=false;_gate.Release();UpdateButtons();}
 }
 private async Task ConfirmStop(){RestoreWindow();if(MessageBox.Show(this,"停止当前 JEV 服务？正在进行的访问可能中断。\n只停止绑定的当前实例，不影响其他程序。","停止服务",MessageBoxButton.OKCancel,MessageBoxImage.Question)==MessageBoxResult.OK)await RunAction("stop");}
 private async void StartClick(object sender,RoutedEventArgs e)=>await RunAction("start");
 private async void StopClick(object sender,RoutedEventArgs e)=>await ConfirmStop();
 private async void RestartClick(object sender,RoutedEventArgs e){if(MessageBox.Show(this,"重启当前 JEV 服务？正在进行的访问可能中断。\n确认正常停止后才会重新启动；失败不重复启动。","重启服务",MessageBoxButton.OKCancel,MessageBoxImage.Question)==MessageBoxResult.OK)await RunAction("restart");}
 private async void RefreshClick(object sender,RoutedEventArgs e){if(DataPanel.Visibility==Visibility.Visible){if(ConfirmNavigationLoss(data:true))await RefreshDataPage();}else if(SettingsPanel.Visibility==Visibility.Visible){if(ConfirmNavigationLoss(settings:true))await LoadSettings();}else await RefreshAsync(true);}
 private void OpenClick(object sender,RoutedEventArgs e)=>OpenWorkspace();
 private async void OpenWorkspace(){
  await RefreshAsync(false);if(_busy||_status!="running"){RestoreWindow();Notify("服务尚未确认就绪，请先检查状态。",true);return;}
  try{Process.Start(new ProcessStartInfo(AccessUrl()+"/"){UseShellExecute=true});}catch(Exception){Notify("无法打开浏览器，请手动使用上方地址。",true);}
 }
 private string AccessUrl(){var host=Instance.Host=="0.0.0.0"?"127.0.0.1":Instance.Host=="::"?"::1":Instance.Host;return $"http://{(host.Contains(':')?"["+host+"]":host)}:{Instance.Port}";}
 private sealed class SecretEditorState
 {
  public SecretEditorState(string key,PasswordBox password,TextBox visible,Button toggle,Grid container){Key=key;Password=password;Visible=visible;Toggle=toggle;Container=container;}
  public string Key{get;} public PasswordBox Password{get;} public TextBox Visible{get;} public Button Toggle{get;} public Grid Container{get;}
  public DispatcherTimer? Timer{get;set;} public bool Showing{get;set;} public bool ShowingSavedValue{get;set;} public string InitialVisibleValue{get;set;}=""; public bool Busy{get;set;}
 }
 private async Task StartServiceAtLogin(){
  if(_status=="running"){Record("登录启动 · 服务已运行");Notify("登录启动已核对，JEV服务正在运行。");return;}
  if(_status!="stopped"){Record($"登录启动未执行 · {Friendly(_status)}");Notify("登录后未能安全启动JEV服务，请打开控制台核对当前状态。",true);return;}
  Record("登录启动 · 正在启动JEV服务");
  if(!await RunAction("start"))Notify("登录后启动JEV服务未完成，请打开控制台核对当前状态。",true);
 }
 private static readonly HashSet<string> RevealableSecretKeys=new(StringComparer.Ordinal){"JEV_STORAGE_PASSWORD"};
 private JsonElement? _configuration;private string _group="system";private readonly Dictionary<string,FrameworkElement> _editors=new();private readonly Dictionary<string,SecretEditorState> _secretEditors=new();private bool _settingsBusy;
 private void ServicePageClick(object sender,RoutedEventArgs e){if(!ConfirmNavigationLoss(data:DataPanel.Visibility==Visibility.Visible,settings:true))return;EnterPage("service");BackToServiceButton.Visibility=Visibility.Collapsed;HideAllSecrets();DataPanel.Visibility=Visibility.Collapsed;SettingsPanel.Visibility=Visibility.Collapsed;MainScroll.Visibility=Visibility.Visible;PageTitle.Text="服务状态";}
 private async void SettingsPageClick(object sender,RoutedEventArgs e){
  if(SettingsPanel.Visibility==Visibility.Visible)return;
  if(!ConfirmNavigationLoss(data:DataPanel.Visibility==Visibility.Visible,settings:true))return;EnterPage("settings");BackToServiceButton.Visibility=Visibility.Visible;
  ClearSecretEditors();_editors.Clear();ClearAccountEditors();
  _group="system";PageTitle.Text="系统设置";
  DataPanel.Visibility=Visibility.Collapsed;MainScroll.Visibility=Visibility.Collapsed;SettingsPanel.Visibility=Visibility.Visible;
  await LoadSettings(false);
 }
 private async Task LoadSettings(bool force=true){
  if(_settingsBusy)return;
  var version=_navigation.Enter("settings");var readRevision=_client.NavigationRevision;
  _configuration=null;ClearSecretEditors();_editors.Clear();ClearAccountEditors();SettingFields.Children.Clear();
  var cached=!force&&_client.TrySettingsSnapshot(out _);
  if(cached&&_client.TrySettingsSnapshot(out var snapshot)){_configuration=snapshot;ConfigPath.Text=Text(snapshot,"config_file");RenderSettings();}
  _settingsLoading=!cached;SettingsPanel.IsEnabled=cached;SaveSettingsButton.IsEnabled=cached;ReloadSettingsButton.IsEnabled=cached;
  if(!cached)Notify("正在读取系统设置…");
  try{
   var configuration=await ReadSettingsForNavigation(force);
   if(!_navigation.IsCurrent(version,"settings")||readRevision!=_client.NavigationRevision)return;
   // A background read must never overwrite fields the operator has started editing.
   if(cached&&HasPendingSettings())return;
   _configuration=configuration;ClearSecretEditors();_editors.Clear();ClearAccountEditors();ConfigPath.Text=Text(configuration,"config_file");RenderSettings();
   if(!cached||force)Notify("参数已读取。");
  }
  catch(Exception ex){if(_navigation.IsCurrent(version,"settings"))Notify(cached?"刷新失败，保留已读取配置。"+ex.Message:ex.Message,true);}
  finally{if(_navigation.IsCurrent(version,"settings")){_settingsLoading=false;SettingsPanel.IsEnabled=true;SaveSettingsButton.IsEnabled=_configuration!=null;ReloadSettingsButton.IsEnabled=true;}}
 }

 private void RenderSettings(){
  HideAllSecrets();SettingFields.Children.Clear();if(_configuration==null)return;

  foreach(var item in _configuration.Value.GetProperty("items").EnumerateArray()){
   var key=Text(item,"key");var itemGroup=Text(item,"group");if(itemGroup!=_group&&!(_group=="system"&&itemGroup=="security"))continue;
   var content=new StackPanel();
   content.Children.Add(new TextBlock{Text=Text(item,"label"),FontSize=13,FontWeight=FontWeights.SemiBold,TextWrapping=TextWrapping.Wrap});
   content.Children.Add(new TextBlock{Text=key,FontSize=10,Foreground=(Brush)FindResource("Muted"),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,3,0,0)});
   if(item.TryGetProperty("help",out var help)&&help.ValueKind==JsonValueKind.String&&!string.IsNullOrWhiteSpace(help.GetString()))content.Children.Add(new TextBlock{Text=help.GetString(),FontSize=11,Foreground=(Brush)FindResource("Muted"),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,5,0,0)});
   if(!_editors.TryGetValue(key,out var editor)){
    var kind=Text(item,"kind");var value=Text(item,"value","");
    if(kind=="boolean"){var box=new ComboBox();box.Items.Add(new ComboBoxItem{Content="启用",Tag="true"});box.Items.Add(new ComboBoxItem{Content="停用",Tag="false"});box.SelectedIndex=value=="true"?0:1;editor=box;}
    else if(kind=="choice"){var box=new ComboBox();foreach(var choice in item.GetProperty("options").EnumerateObject()){var option=new ComboBoxItem{Content=choice.Value.GetString(),Tag=choice.Name};box.Items.Add(option);if(choice.Name==value)box.SelectedItem=option;}if(box.SelectedItem==null)box.SelectedIndex=0;editor=box;}
    else if(kind=="secret"){
     var password=new PasswordBox{ToolTip=item.GetProperty("configured").GetBoolean()?"已配置，留空不修改":"未配置"};
     var visible=new TextBox{Visibility=Visibility.Collapsed};
     var toggle=new Button{Content="显示",MinWidth=64,MinHeight=36,Padding=new Thickness(12,7,12,7),Margin=new Thickness(8,0,0,0),ToolTip="在当前输入框显示或隐藏内容"};
     var fields=new Grid();fields.Children.Add(password);fields.Children.Add(visible);
     var container=new Grid();container.ColumnDefinitions.Add(new ColumnDefinition());container.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});container.Children.Add(fields);Grid.SetColumn(toggle,1);container.Children.Add(toggle);
     var state=new SecretEditorState(key,password,visible,toggle,container);toggle.Click+=async(_,_)=>await ToggleSecretAsync(key);_secretEditors[key]=state;editor=password;
     System.Windows.Automation.AutomationProperties.SetName(visible,Text(item,"label")+"（明文）");System.Windows.Automation.AutomationProperties.SetName(toggle,Text(item,"label")+"显示或隐藏");
    }
    else editor=new TextBox{Text=value};
    System.Windows.Automation.AutomationProperties.SetName(editor,Text(item,"label"));_editors[key]=editor;
   }
   editor.IsEnabled=!(item.TryGetProperty("read_only",out var readOnly)&&readOnly.GetBoolean());
   FrameworkElement input=editor;if(_secretEditors.TryGetValue(key,out var secret))input=secret.Container;
   if(input.Parent is Panel previous)previous.Children.Remove(input);input.Margin=new Thickness(0,10,0,0);content.Children.Add(input);
   SettingFields.Children.Add(new Border{Background=Brushes.White,Padding=new Thickness(14),CornerRadius=new CornerRadius(6),Child=content,Margin=new Thickness(0,0,0,8)});
  }
  if(_group=="system"){AppendNetworkControls();AppendAccountControls();}
 }
 private async void ReloadSettingsClick(object sender,RoutedEventArgs e){if(HasPendingSettings()&&MessageBox.Show(this,"重新读取将丢弃未保存修改。","重新读取",MessageBoxButton.OKCancel)!=MessageBoxResult.OK)return;await LoadSettings();}
 private async void SaveSettingsClick(object sender,RoutedEventArgs e){
  if(_settingsBusy||_configuration==null)return;
  if(HasPendingAccount()){Notify("新密码请使用“重置密码”提交；部署选项尚未保存。",true);return;}
  if(_group=="system"&&MessageBox.Show(this,"保存系统设置？监听地址和部署选项将在重启服务后生效。外部访问仍须JWT；本操作不修改Windows防火墙。","保存设置",MessageBoxButton.OKCancel,MessageBoxImage.Question)!=MessageBoxResult.OK)return;
  _settingsBusy=true;SettingsPanel.IsEnabled=false;SaveSettingsButton.IsEnabled=false;ReloadSettingsButton.IsEnabled=false;
  try{var values=new Dictionary<string,string>();foreach(var pair in _editors){values[pair.Key]=pair.Value switch {PasswordBox password=>CurrentSecretValue(pair.Key,password),ComboBox box=>(string)((ComboBoxItem)box.SelectedItem).Tag,TextBox text=>text.Text,_=>""};}
   _configuration=await _client.SaveSettingsAsync(Text(_configuration.Value,"revision"),values);ClearSecretEditors();_editors.Clear();RenderSettings();await RefreshAsync(false);Notify("已保存，重启服务后生效。");Record("保存参数");
  }catch(Exception ex){Notify(ex.Message,true);}finally{_settingsBusy=false;SettingsPanel.IsEnabled=true;SaveSettingsButton.IsEnabled=true;ReloadSettingsButton.IsEnabled=true;}
 }
 private void LogsClick(object sender,RoutedEventArgs e){try{Process.Start(new ProcessStartInfo(_client.Settings.LogDirectory()){UseShellExecute=true});}catch(Exception ex){Notify(ex.Message,true);}}
 private void InstallDirectoryClick(object sender,RoutedEventArgs e)=>OpenDirectory(_client.Settings.InstallDirectory(),"安装目录");
 private void DataDirectoryClick(object sender,RoutedEventArgs e)=>OpenDirectory(_client.Settings.DataDirectory(),"数据目录");
 private void OpenDirectory(string path,string label){try{if(!Directory.Exists(path))throw new InvalidOperationException(label+"不存在。");Process.Start(new ProcessStartInfo(path){UseShellExecute=true});}catch(Exception ex){Notify("无法打开"+label+"："+ex.Message,true);}}
 private string Diagnostic()=>string.Join(Environment.NewLine,new[]{"JEV 诊断",$"生成时间：{DateTime.Now:yyyy-MM-dd HH:mm:ss zzz}",$"状态：{Friendly(_status)}",$"核对时间：{(_checked.HasValue?_checked.Value.ToString("yyyy-MM-dd HH:mm:ss"):"尚未核对")}",$"当前构建：{Instance.ReleaseId}",$"内容指纹：{Instance.ContentHash}",$"环境：{(Instance.TestOnly?"开发环境":"本机安装")}",$"本机地址：http://{Instance.Host}:{Instance.Port}",PidText.Text,"","本次控制操作（不包含控制器原始输出）："}.Concat(_events));
 private void DiagnosticClick(object sender,RoutedEventArgs e){
  var dialog=new Window{Title="JEV · 本机诊断",Owner=this,Width=760,Height=490,WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=new SolidColorBrush(Color.FromRgb(244,247,245))};
  var panel=new DockPanel{Margin=new Thickness(18)};var buttons=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right};
  var copy=new Button{Content="复制诊断摘要",Margin=new Thickness(0,0,10,0)};var close=new Button{Content="关闭"};buttons.Children.Add(copy);buttons.Children.Add(close);DockPanel.SetDock(buttons,Dock.Bottom);panel.Children.Add(buttons);
  var text=new TextBox{Text=Diagnostic(),IsReadOnly=true,TextWrapping=TextWrapping.Wrap,VerticalContentAlignment=VerticalAlignment.Top,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Margin=new Thickness(0,0,0,14)};System.Windows.Automation.AutomationProperties.SetName(text,"诊断摘要");panel.Children.Add(text);
  copy.Click+=(_,_)=>{try{Clipboard.SetText(text.Text);copy.Content="已复制";}catch{copy.Content="复制失败，请手动选择";}};close.Click+=(_,_)=>dialog.Close();dialog.Content=panel;dialog.ShowDialog();
 }
 private string LauncherExecutable()=>_client.Settings.UserLauncher??Environment.ProcessPath??throw new InvalidOperationException("无法确定Launcher程序路径。");
 private void RefreshStartupSetting(){
  try{if(_client.Settings.PackageRoot!=null)StartupRegistration.MigrateLegacyEntry(LauncherExecutable(),_startupConfig);StartupCheck.IsChecked=StartupRegistration.IsEnabled(LauncherExecutable(),_startupConfig);StartupCheck.IsEnabled=true;StartupStatusText.Text=StartupCheck.IsChecked==true?"已启用 · 登录后自动启动服务":"未启用 · 需手动启动服务";}
  catch(Exception ex){StartupCheck.IsChecked=false;StartupCheck.IsEnabled=false;StartupStatusText.Text="无法读取开机启动状态";StartupCheck.ToolTip=ex.Message;}
 }
 private void StartupCheckClick(object sender,RoutedEventArgs e){
  var enabled=StartupCheck.IsChecked==true;
  try{StartupRegistration.SetEnabled(enabled,LauncherExecutable(),_startupConfig);RefreshStartupSetting();Notify(enabled?"已启用开机启动；下次登录Windows后将自动启动JEV服务，控制台驻留托盘。":"已关闭开机启动；下次登录后需手动启动JEV服务。");Record(enabled?"启用开机启动":"关闭开机启动");}
  catch(Exception ex){RefreshStartupSetting();Notify("开机启动设置未修改："+ex.Message,true);}
 }
 public void RestoreWindow(){ShowInTaskbar=true;Show();WindowState=WindowState.Normal;Activate();}
 private void HideClick(object sender,RoutedEventArgs e)=>HideToTray();
 private void HideToTray(bool explain=false){HideAllSecrets();ShowInTaskbar=false;Hide();if(explain&&!_trayHintShown){_trayHintShown=true;_tray.ShowBalloonTip(5000,"JEV仍在运行","窗口已收起到任务栏托盘。使用“退出 JEV”将先停止服务再退出。",Forms.ToolTipIcon.Info);}}
 private void WindowStateChanged(object? sender,EventArgs e){if(WindowState==WindowState.Minimized)HideToTray(true);}
 private void WindowClosing(object? sender,CancelEventArgs e){if(!_exit){e.Cancel=true;HideToTray(true);}}
 private async void ExitClick(object sender,RoutedEventArgs e)=>await ExitAsync();
 private async void UpdateClick(object sender,RoutedEventArgs e){
  if(_client.Settings.UserLauncher==null){Notify("当前为完整便携包，请使用已下载的新完整包更新；保留原数据目录。",true);return;}
  await ExitAsync(update:true);
 }
 private async Task ExitAsync(bool update=false){
  if(_busy||_dataBusy||_settingsBusy){RestoreWindow();Notify("控制操作尚未结束，请等待后退出。",true);return;}
  _busy=true;_timer.Stop();UpdateButtons();SettingsNav.IsEnabled=false;SettingsPanel.IsEnabled=false;DataPanel.IsEnabled=false;
  try{
   RestoreWindow();if(!ConfirmNavigationLoss(data:true,settings:true,discard:false))return;
   Notify("正在核对服务，完成后退出…");
   var exited=await ExitLifecycle.RunAsync(_gate,ReadState,state=>{
    var prompt=update?"停止服务并检查更新？确认后退出当前控制台；只有你执行此操作才会访问更新服务器。":state.Status=="stopped"?"退出 JEV？":"退出 JEV 将先正常停止当前服务。正在进行的访问可能中断；服务未确认停止时主程序不会假装退出。";
    return MessageBox.Show(this,prompt,"退出 JEV",MessageBoxButton.OKCancel,MessageBoxImage.Question)==MessageBoxResult.OK;
   },async(action,revision)=>{Notify("正在停止服务，请稍候…");await _client.ControlAsync(action,revision);},()=>{
    if(update){
     var info=new ProcessStartInfo(_client.Settings.UserLauncher!){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=_client.Settings.InstallDirectory()};
     info.ArgumentList.Add("--update");info.ArgumentList.Add("--wait-for-pid");info.ArgumentList.Add(Environment.ProcessId.ToString());
     if(_startupConfig!=null){info.ArgumentList.Add("--config");info.ArgumentList.Add(_startupConfig);}
     _ = Process.Start(info)??throw new InvalidOperationException("无法启动更新程序，未退出。");
    }
    _exit=true;_tray.Visible=false;_tray.Dispose();System.Windows.Application.Current.Shutdown();
   });
   if(!exited)Notify("已取消退出，服务状态未更改。");
  }catch(Exception ex){Notify("未退出："+ex.Message,true);Record("退出未完成；保留控制台与服务状态。");}
  finally{if(!_exit){_busy=false;SettingsNav.IsEnabled=true;SettingsPanel.IsEnabled=true;DataPanel.IsEnabled=true;_timer.Start();UpdateButtons();}}
 }
 private async void AcceptConfigurationClick(object sender,RoutedEventArgs e){
  if(_busy||_settingsBusy||_dataBusy)return;
  _settingsBusy=true;UpdateButtons();
  try{
   var settings=await _client.ReadSettingsAsync();
   var summary=string.Join("\n",settings.GetProperty("items").EnumerateArray().Where(x=>Text(x,"key") is "JEV_HOST" or "JEV_PORT" or "JEV_DEPLOYMENT_PROFILE" or "JEV_JWT_TTL_SECONDS").Select(x=>Text(x,"label")+"："+Text(x,"value")));
   if(MessageBox.Show(this,"请核对当前文件中的配置：\n"+Text(settings,"config_file")+"\n\n"+summary+"\n\n接纳仅更新配置指纹，不启动服务、不切换版本、不修改数据库。无效或越界配置仍会被拒绝。","核对并接纳配置",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return;
   _configuration=await _client.AcceptSettingsAsync(Text(settings,"revision"));ClearSecretEditors();_editors.Clear();RenderSettings();await RefreshAsync(false);Notify("配置已核对接纳，可以启动服务。");Record("核对并接纳配置");
  }catch(Exception ex){Notify(ex.Message,true);}finally{_settingsBusy=false;UpdateButtons();}
 }
 internal void ReleaseRuntimeOwnership()=>_runtimeJob.Dispose();
}
