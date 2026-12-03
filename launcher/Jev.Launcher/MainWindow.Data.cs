using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using Microsoft.Win32;

namespace Jev.Launcher;

public partial class MainWindow
{
 private bool _dataBusy;
 private JsonElement? _dataState;
 private DispatcherTimer? _storagePasswordTimer;
 private bool _storagePasswordShowing;
 private bool _storagePasswordShowingSavedValue;
 private bool _storagePasswordBusy;
 private string _storagePasswordInitialValue="";

 private async void DataPageClick(object sender,RoutedEventArgs e)
 {
  if(DataPanel.Visibility==Visibility.Visible)return;
  if(!ConfirmNavigationLoss(settings:true))return;
  EnterPage("data");HideAllSecrets();ClearSecretEditors();_editors.Clear();ClearAccountEditors();_group="data";BackToServiceButton.Visibility=Visibility.Visible;
  MainScroll.Visibility=Visibility.Collapsed;
  SettingsPanel.Visibility=Visibility.Collapsed;
  DataPanel.Visibility=Visibility.Visible;
  PageTitle.Text="数据管理";
  await RefreshDataPage(false);
 }

 private async void DataRefreshClick(object sender,RoutedEventArgs e){if(ConfirmNavigationLoss(data:true))await RefreshDataPage();}

 private async Task RefreshDataPage(bool force=true)
 {
  if(_dataBusy)return;
  var version=_navigation.Enter("data");var readRevision=_client.NavigationRevision;_dataState=null;
  var cached=!force&&_client.TrySettingsSnapshot(out _)&&_client.TryDataSnapshot(out _);
  if(cached&&_client.TrySettingsSnapshot(out var configurationSnapshot)&&_client.TryDataSnapshot(out var dataSnapshot)){
   _configuration=configurationSnapshot;_editors.Clear();RenderDataSettings();_dataState=dataSnapshot;RenderData(dataSnapshot);
  }
  _dataLoading=!cached;DataPanel.IsEnabled=cached;DataPanel.Opacity=1;
  if(!cached)Notify("正在读取数据管理…");
  try
  {
   // These reads are independent; do not pay two sequential helper startup costs.
   var settingsRead=ReadSettingsForNavigation(force);var dataRead=ReadDataForNavigation(force);
   await Task.WhenAll(settingsRead,dataRead);
   if(!_navigation.IsCurrent(version,"data")||readRevision!=_client.NavigationRevision)return;
   if(cached&&HasPendingData())return;
   _configuration=await settingsRead;_editors.Clear();RenderDataSettings();_dataState=await dataRead;RenderData(_dataState.Value);
   if(!cached||force)Notify("数据库连接、备份计划和运行状态已读取。");
  }
  catch(Exception ex){if(_navigation.IsCurrent(version,"data"))Notify(cached?"刷新失败，保留已读取配置。"+ex.Message:ex.Message,true);}
  finally{if(_navigation.IsCurrent(version,"data")){_dataLoading=false;DataPanel.IsEnabled=_dataState!=null;DataPanel.Opacity=1;}}
 }

 private JsonElement DataSetting(string key)
 {
  if(_configuration==null)throw new InvalidOperationException("请先读取配置。");
  foreach(var item in _configuration.Value.GetProperty("items").EnumerateArray())
   if(Text(item,"key")==key)return item;
  throw new InvalidOperationException("当前安装缺少数据管理参数："+key);
 }

 private string DataSettingValue(string key,string fallback="")
 {
  var item=DataSetting(key);
  return item.TryGetProperty("value",out var value)&&value.ValueKind==JsonValueKind.String?value.GetString()??fallback:fallback;
 }

 private bool DataSettingEnabled(string key,bool fallback=false)
 {
  var value=DataSettingValue(key,fallback?"true":"false");
  return value.Equals("true",StringComparison.OrdinalIgnoreCase);
 }

 private string StorageTarget()
 {
  if(StorageMssqlChoice.IsChecked==true)return "mssql";
  if(StorageMysqlChoice.IsChecked==true)return "mysql";
  return "sqlite";
 }

 private static string TargetLabel(string target)=>target switch{"mssql"=>"SQL Server","mysql"=>"MySQL",_=>"SQLite"};

 private void RenderDataSettings()
 {
  if(_configuration==null)return;
  var target=DataSettingValue("JEV_STORAGE_TARGET","sqlite");
  StorageSqliteChoice.IsChecked=target=="sqlite";
  StorageMssqlChoice.IsChecked=target=="mssql";
  StorageMysqlChoice.IsChecked=target=="mysql";
  StorageHostBox.Text=DataSettingValue("JEV_STORAGE_HOST");
  StoragePortBox.Text=DataSettingValue("JEV_STORAGE_PORT","0");
  StorageDatabaseBox.Text=DataSettingValue("JEV_STORAGE_DATABASE");
  StorageUsernameBox.Text=DataSettingValue("JEV_STORAGE_USERNAME");
  ResetStoragePasswordEditor();
  StoragePasswordBox.Password="";
  StoragePasswordBox.ToolTip=DataSetting("JEV_STORAGE_PASSWORD").GetProperty("configured").GetBoolean()?"已保存密码；留空继续使用原值":"尚未保存密码";
  StorageTlsCaBox.Text=DataSettingValue("JEV_STORAGE_TLS_CA");
  StorageBackupToolBox.Text=DataSettingValue("JEV_STORAGE_BACKUP_TOOL");
  BackupEnabledCheck.IsChecked=DataSettingEnabled("JEV_BACKUP_ENABLED");
  BackupIntervalBox.Text=DataSettingValue("JEV_BACKUP_INTERVAL_HOURS","24");
  BackupIncludeCacheCheck.IsChecked=DataSettingEnabled("JEV_BACKUP_INCLUDE_CACHE",true);
  UpdateStorageTargetVisibility();
 }

 private void StorageTargetChanged(object sender,RoutedEventArgs e)=>UpdateStorageTargetVisibility();

 private void UpdateStorageTargetVisibility()
 {
  if(ExternalConnectionFields==null)return;
  var target=StorageTarget();
  var external=target!="sqlite";
  ExternalConnectionFields.Visibility=external?Visibility.Visible:Visibility.Collapsed;
  SqliteConnectionHint.Visibility=external?Visibility.Collapsed:Visibility.Visible;
  StorageTlsPanel.Visibility=target=="mysql"?Visibility.Visible:Visibility.Collapsed;
  StorageBackupToolPanel.Visibility=target=="mysql"?Visibility.Visible:Visibility.Collapsed;
  DataTestButton.Content=target=="sqlite"?"测试本机驱动":"测试连接";
  if(StoragePortBox!=null&&(string.IsNullOrWhiteSpace(StoragePortBox.Text)||StoragePortBox.Text.Trim()=="0"))StoragePortBox.Text=target=="mssql"?"1433":target=="mysql"?"3306":"0";
 }

 private Dictionary<string,string> ConnectionValues()
 {
  var target=StorageTarget();
  var values=new Dictionary<string,string>{{"JEV_STORAGE_TARGET",target}};
  if(target=="sqlite")return values;
  values["JEV_STORAGE_HOST"]=StorageHostBox.Text.Trim();
  values["JEV_STORAGE_PORT"]=StoragePortBox.Text.Trim();
  values["JEV_STORAGE_DATABASE"]=StorageDatabaseBox.Text.Trim();
  values["JEV_STORAGE_USERNAME"]=StorageUsernameBox.Text.Trim();
  values["JEV_STORAGE_PASSWORD"]=StoragePasswordValue();
  if(target=="mysql")
  {
   values["JEV_STORAGE_TLS_CA"]=StorageTlsCaBox.Text.Trim();
   values["JEV_STORAGE_BACKUP_TOOL"]=StorageBackupToolBox.Text.Trim();
  }
  return values;
 }

 private Dictionary<string,string> BackupValues()=>new()
 {
  ["JEV_BACKUP_ENABLED"]=BackupEnabledCheck.IsChecked==true?"true":"false",
  ["JEV_BACKUP_INTERVAL_HOURS"]=BackupIntervalBox.Text.Trim(),
  ["JEV_BACKUP_INCLUDE_CACHE"]=BackupIncludeCacheCheck.IsChecked==true?"true":"false",
 };

 private async Task SaveDataSettings(Dictionary<string,string> values,string message)
 {
  if(_dataBusy||_configuration==null)return;
  var before=DataFormValues();var connectionSaved=values.ContainsKey("JEV_STORAGE_TARGET");
  _dataBusy=true;DataPanel.IsEnabled=false;
  try
  {
   _configuration=await _client.SaveSettingsAsync(Text(_configuration.Value,"revision"),values);
   _editors.Clear();
   RenderDataSettings();RestoreOtherDataSection(before,connectionSaved);
   if(_dataState is JsonElement state)RenderData(state);
   Notify(message);Record(message);
  }
  catch(Exception ex){Notify(ex.Message,true);}
  finally{_dataBusy=false;DataPanel.IsEnabled=true;}
 }

 private async void DataConnectionSaveClick(object sender,RoutedEventArgs e)
 {
  await SaveDataSettings(ConnectionValues(),"连接配置已保存到 jev.env；保存本身不会迁移或切换运行数据库。");
 }

 private async void DataBackupSettingsSaveClick(object sender,RoutedEventArgs e)
 {
  await SaveDataSettings(BackupValues(),"备份计划已保存到 jev.env；重启JEV服务后由服务端调度执行。");
 }

 private async void DataTestClick(object sender,RoutedEventArgs e)
 {
  if(_dataBusy||_configuration==null)return;
  _dataBusy=true;DataPanel.IsEnabled=false;Notify("正在测试当前填写的连接；不会写入配置或迁移数据…");
  try
  {
   var result=await _client.DataAsync("data-test",new{expected_revision=Text(_configuration.Value,"revision"),values=ConnectionValues()});
   Notify(Text(result,"message"));Record("数据库连接测试通过 · "+TargetLabel(StorageTarget()));
  }
  catch(Exception ex){Notify(ex.Message,true);Record("数据库连接测试未通过");}
  finally{_dataBusy=false;DataPanel.IsEnabled=true;}
 }

 private void RenderData(JsonElement state)
 {
  _dataState=state;
  var old=Text(state,"layout")=="legacy";
  var engine=Text(state,"engine","sqlite");
  var target=Text(state,"target","sqlite");
  DataEngineValue.Text=TargetLabel(engine);
  DataLayoutValue.Text=old?"分模块布局 · 建议整理":"统一仓储合同";
  DataTargetValue.Text=TargetLabel(target);
  StorageSummary.Text="运行数据库："+TargetLabel(engine)+"  ·  "+(old?"分模块布局（待整理）":"统一仓储合同")+"\n配置目标："+TargetLabel(target);
  MigrateButton.IsEnabled=old;
  ExternalMigrateButton.IsEnabled=state.GetProperty("external_switch_available").GetBoolean();
  ExternalRollbackButton.IsEnabled=state.GetProperty("external_rollback_available").GetBoolean();
  StorageSwitchMessage.Text=Text(state,"switch_message");
  StorageFiles.Text=string.Join("\n",state.GetProperty("files").EnumerateArray().Select(x=>$"{Text(x,"role")}  ·  {x.GetProperty("bytes").GetInt64()/1048576d:0.00} MB\n{Text(x,"path")}"));
  ImportCoreButton.IsEnabled=state.TryGetProperty("core_import_available",out var canImport)&&canImport.GetBoolean();
  if(state.TryGetProperty("integration",out var integration)){
   if(integration.GetProperty("available").GetBoolean()){
    var sources=integration.GetProperty("sources").GetInt32();var targets=integration.GetProperty("targets").GetInt32();var tasks=integration.GetProperty("tasks").GetInt32();
    IntegrationDataSummary.Text=$"来源连接 {sources}  ·  目标连接 {targets}  ·  任务 {tasks}"+(sources+targets+tasks==0?"\n当前库没有集成配置，可新增连接和任务，或导入原安装的 sqlite.db。":"");
   }else IntegrationDataSummary.Text=Text(integration,"message");
  }
  IntegrationDataLocation.Text=engine=="sqlite"?state.GetProperty("files").EnumerateArray().Where(x=>Text(x,"role")=="core").Select(x=>Text(x,"path")).FirstOrDefault():"当前连接："+DataSettingValue("JEV_STORAGE_HOST")+" / "+DataSettingValue("JEV_STORAGE_DATABASE");
  var portability=state.GetProperty("portability");
  MigrationReadiness.Text=$"可移植存储合同 v{portability.GetProperty("contract_version").GetInt32()} · {portability.GetProperty("expected_tables").GetInt32()} 张表\n{Text(portability,"message")}";
  DriverRows.Text=string.Join("\n\n",state.GetProperty("drivers").EnumerateArray().Select(x=>$"{Text(x,"name")}  {Text(x,"version")}  ·  {(x.GetProperty("available").GetBoolean()?"可用":"未安装")}\n{Text(x,"usage")}"));
  BackupDirectoryBox.Text=Text(state,"backup_directory","");
  RenderBackupState(state);
  RenderBackupRows(state.GetProperty("backups"));
 }

 private static string LocalTimestamp(string value)
 {
  return DateTimeOffset.TryParse(value,out var parsed)?parsed.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss"):"尚无记录";
 }

 private void RenderBackupState(JsonElement state)
 {
  var enabled=_configuration!=null&&DataSettingEnabled("JEV_BACKUP_ENABLED");
  var intervalText=_configuration==null?"24":DataSettingValue("JEV_BACKUP_INTERVAL_HOURS","24");
  var interval=int.TryParse(intervalText,out var parsed)&&parsed>0?parsed:24;
  DataBackupPlanValue.Text=enabled?$"每 {interval} 小时":"未启用";
  var backup=state.GetProperty("backup_status");
  BackupLastRun.Text=LocalTimestamp(Text(backup,"at",""));
  BackupLastResult.Text=Text(backup,"message","尚无自动备份记录");
  DateTimeOffset? latest=null;
  foreach(var item in state.GetProperty("backups").EnumerateArray())
  {
   if(DateTimeOffset.TryParse(Text(item,"created_at",""),out var value)){latest=value;break;}
  }
  string next;
  if(!enabled)next="未启用";
  else if(Text(backup,"status","")=="failed")next="失败后等待重试（不超过1小时）";
  else if(latest==null)next="服务启动后立即检查";
  else
  {
   var due=latest.Value.AddHours(interval).ToLocalTime();
   next=due<=DateTimeOffset.Now?"已到执行时间，等待服务检查":due.ToString("yyyy-MM-dd HH:mm:ss");
  }
  BackupNextRun.Text=next;DataBackupNextValue.Text=next;
 }

 private void RenderBackupRows(JsonElement backups)
 {
  BackupRows.Children.Clear();
  foreach(var item in backups.EnumerateArray().Take(8))
  {
   var row=new DockPanel{Margin=new Thickness(0,0,0,8)};
   var verify=new Button{Content="核验",Tag=Text(item,"id"),Margin=new Thickness(10,0,0,0),Padding=new Thickness(11,6,11,6),MinHeight=32};
   verify.Click+=DataVerifyClick;DockPanel.SetDock(verify,Dock.Right);row.Children.Add(verify);
   var reason=Text(item,"reason") switch{"automatic"=>"自动备份","manual"=>"手动备份",var x=>x};
   row.Children.Add(new TextBlock{Text=LocalTimestamp(Text(item,"created_at",""))+"  ·  "+reason+$"\n{item.GetProperty("bytes").GetInt64()/1048576d:0.00} MB  ·  {Text(item,"id")}",TextWrapping=TextWrapping.Wrap,VerticalAlignment=VerticalAlignment.Center,FontSize=12});
   BackupRows.Children.Add(row);
  }
  if(BackupRows.Children.Count==0)BackupRows.Children.Add(new TextBlock{Text="暂无备份",Foreground=(System.Windows.Media.Brush)FindResource("Muted")});
 }

 private async Task DataAction(string action,object? payload=null)
 {
  if(_dataBusy||_busy||_settingsBusy)return;
  _dataBusy=true;DataPanel.IsEnabled=false;Notify("正在处理，请等待结果…");
  try
  {
   var result=await _client.DataAsync(action,payload);
   if(action is "data-migrate" or "data-external-migrate" or "data-external-rollback"){
    _configuration=await _client.ReadSettingsAsync();_editors.Clear();RenderDataSettings();await RefreshAsync(false);
   }
   _dataState=await _client.DataAsync("data-status");RenderData(_dataState.Value);
   if(action=="data-preflight")MigrationReadiness.Text=Text(result,"message")+" 阻断项："+result.GetProperty("blockers").GetArrayLength();
   var message=action switch
   {
    "data-backup"=>"备份完成："+Text(result,"id"),
    "data-migrate"=>"整理完成。旧库和迁移前备份均保留，下次启动使用双库。",
    "data-external-migrate"=>"迁移、指纹核对和运行数据库切换完成；下次启动生效。",
    "data-external-rollback"=>"外部库已备份，14表核验与SQLite回退完成；下次启动生效。",
    "data-verify"=>"备份指纹和数据库完整性核验通过。",
    "data-preflight"=>Text(result,"message"),
    _=>"操作完成。"
   };
   Notify(message);Record(action+"完成");
  }
  catch(Exception ex){Notify(ex.Message,true);}
  finally{_dataBusy=false;DataPanel.IsEnabled=true;}
 }

 private async void DataBackupClick(object sender,RoutedEventArgs e)=>await DataAction("data-backup");
 private async void ImportCoreClick(object sender,RoutedEventArgs e){
  if(_dataBusy||_busy||_settingsBusy||!ConfirmNavigationLoss(data:true))return;
  var dialog=new OpenFileDialog{Title="选择原安装或备份中的 sqlite.db",Filter="JEV 核心数据库 (sqlite.db)|sqlite.db",CheckFileExists=true};
  if(dialog.ShowDialog(this)!=true)return;
  _dataBusy=true;DataPanel.IsEnabled=false;
  try{
   var preview=await _client.DataAsync("data-import-preview",new{path=dialog.FileName});
   static string Counts(JsonElement item)=>$"来源 {item.GetProperty("sources").GetInt32()} / 目标 {item.GetProperty("targets").GetInt32()} / 任务 {item.GetProperty("tasks").GetInt32()}";
   if(MessageBox.Show(this,"当前库："+Counts(preview.GetProperty("current"))+"\n导入库："+Counts(preview.GetProperty("incoming"))+"\n"+Text(preview,"path")+"\n\n请先停止服务。确认后先备份当前数据库，再用所选核心库替换，不合并配置。来源文件、当前缓存及 jev.env 保留；跨机器或Windows账户的连接密码可能需要重新输入。","确认导入数据库",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return;
   var result=await _client.DataAsync("data-import",preview);
   _dataState=await _client.DataAsync("data-status");RenderData(_dataState.Value);Notify("核心数据库导入完成，原库备份及缓存已保留。启动服务后重新读取集成页面。");Record("导入核心数据库");
  }catch(Exception ex){Notify(ex.Message,true);}finally{_dataBusy=false;DataPanel.IsEnabled=true;}
 }
 private async void DataPreflightClick(object sender,RoutedEventArgs e)=>await DataAction("data-preflight");
 private async void DataExternalMigrateClick(object sender,RoutedEventArgs e)
 {
  if(MessageBox.Show(this,"仅可使用专用空目标数据库。此操作会停服检查、创建外部结构、复制14张业务表、逐表核对内容指纹并修改下次启动的运行数据库；本地SQLite和迁移前备份保留。是否继续？","迁移并切换运行数据库",MessageBoxButton.OKCancel,MessageBoxImage.Warning)==MessageBoxResult.OK)await DataAction("data-external-migrate");
 }
 private async void DataExternalRollbackClick(object sender,RoutedEventArgs e)
 {
  if(MessageBox.Show(this,"请先停止服务。操作会先创建外部数据库原生备份；若外部库已有新增或修改，将反向迁移全部14张业务表到新的SQLite暂存库并逐表核对后再切换，绝不会直接启用旧SQLite。是否继续？","安全回退到 SQLite",MessageBoxButton.OKCancel,MessageBoxImage.Warning)==MessageBoxResult.OK)await DataAction("data-external-rollback");
 }
 private async void DataVerifyClick(object sender,RoutedEventArgs e)=>await DataAction("data-verify",new{id=(string)((Button)sender).Tag});
 private async void DataMigrateClick(object sender,RoutedEventArgs e)
 {
  if(MessageBox.Show(this,"请先停止服务。将先备份并核对遗留数据库，再整理为 sqlite.db 和 cache.db；旧文件保留，遇数据冲突不覆盖。","整理数据库",MessageBoxButton.OKCancel,MessageBoxImage.Warning)==MessageBoxResult.OK)await DataAction("data-migrate");
 }

 private void BrowseTlsClick(object sender,RoutedEventArgs e)
 {
  var dialog=new OpenFileDialog{Title="选择MySQL TLS CA证书",Filter="证书文件 (*.pem;*.crt;*.cer)|*.pem;*.crt;*.cer|所有文件 (*.*)|*.*",CheckFileExists=true};
  if(dialog.ShowDialog(this)==true)StorageTlsCaBox.Text=dialog.FileName;
 }

 private void BrowseBackupToolClick(object sender,RoutedEventArgs e)
 {
  var dialog=new OpenFileDialog{Title="选择 mysqldump.exe",Filter="mysqldump.exe|mysqldump.exe|可执行文件 (*.exe)|*.exe",CheckFileExists=true};
  if(dialog.ShowDialog(this)==true)StorageBackupToolBox.Text=dialog.FileName;
 }

 private void OpenBackupDirectoryClick(object sender,RoutedEventArgs e)
 {
  try
  {
   if(string.IsNullOrWhiteSpace(BackupDirectoryBox.Text))throw new InvalidOperationException("备份目录尚未读取。");
   Process.Start(new ProcessStartInfo(BackupDirectoryBox.Text){UseShellExecute=true});
  }
  catch(Exception ex){Notify(ex.Message,true);}
 }

 private string CurrentSecretValue(string key,PasswordBox password)
 {
  if(!_secretEditors.TryGetValue(key,out var state)||!state.Showing)return password.Password;
  return state.ShowingSavedValue&&state.Visible.Text==state.InitialVisibleValue?"":state.Visible.Text;
 }

 private async Task ToggleSecretAsync(string key)
 {
  if(!_secretEditors.TryGetValue(key,out var state)||_configuration==null||_settingsBusy||state.Busy)return;
  if(state.Showing){HideSecret(state);return;}
  var value=state.Password.Password;var fromSaved=false;
  try
  {
   if(string.IsNullOrEmpty(value))
   {
    if(!RevealableSecretKeys.Contains(key)){Notify("已保存值不支持回显；输入新值后可在当前输入框显示。");return;}
    state.Busy=true;state.Toggle.IsEnabled=false;
    var result=await _client.RevealSecretAsync(key,Text(_configuration.Value,"revision"));
    if(!result.GetProperty("available").GetBoolean()){Notify("没有可查看的明文值；旧哈希密码只能重新设置。");return;}
    value=Text(result,"value","");fromSaved=true;
   }
   state.InitialVisibleValue=value;state.ShowingSavedValue=fromSaved;state.Visible.Text=value;state.Password.Visibility=Visibility.Collapsed;state.Visible.Visibility=Visibility.Visible;state.Toggle.Content="隐藏";state.Showing=true;
   state.Timer?.Stop();state.Timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(30)};state.Timer.Tick+=(_,_)=>HideSecret(state);state.Timer.Start();state.Visible.Focus();state.Visible.CaretIndex=state.Visible.Text.Length;
  }
  catch(Exception ex){Notify(ex.Message,true);}
  finally{state.Busy=false;state.Toggle.IsEnabled=true;}
 }

 private void HideSecret(SecretEditorState state)
 {
  if(!state.Showing)return;
  state.Timer?.Stop();
  if(!state.ShowingSavedValue||state.Visible.Text!=state.InitialVisibleValue)state.Password.Password=state.Visible.Text;
  state.Visible.Clear();state.Visible.Visibility=Visibility.Collapsed;state.Password.Visibility=Visibility.Visible;state.Toggle.Content="显示";state.Showing=false;state.ShowingSavedValue=false;state.InitialVisibleValue="";
 }

 private void HideAllSecrets()
 {
  HideAccountSecrets();
  foreach(var state in _secretEditors.Values.ToArray())HideSecret(state);
  HideStoragePassword();
 }

 private void ClearSecretEditors()
 {
  foreach(var state in _secretEditors.Values){state.Timer?.Stop();state.Visible.Clear();}
  _secretEditors.Clear();
 }

 private async void ToggleStoragePasswordClick(object sender,RoutedEventArgs e)
 {
  if(_configuration==null||_dataBusy||_settingsBusy||_storagePasswordBusy)return;
  if(_storagePasswordShowing){HideStoragePassword();return;}
  var value=StoragePasswordBox.Password;var fromSaved=false;
  try
  {
   if(string.IsNullOrEmpty(value))
   {
    _storagePasswordBusy=true;StoragePasswordToggleButton.IsEnabled=false;
    var result=await _client.RevealSecretAsync("JEV_STORAGE_PASSWORD",Text(_configuration.Value,"revision"));
    if(!result.GetProperty("available").GetBoolean()){Notify("没有可查看的数据库密码；请直接输入新密码。");return;}
    value=Text(result,"value","");fromSaved=true;
   }
   _storagePasswordInitialValue=value;_storagePasswordShowingSavedValue=fromSaved;StoragePasswordVisibleBox.Text=value;StoragePasswordBox.Visibility=Visibility.Collapsed;StoragePasswordVisibleBox.Visibility=Visibility.Visible;StoragePasswordToggleButton.Content="隐藏";_storagePasswordShowing=true;
   _storagePasswordTimer?.Stop();_storagePasswordTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(30)};_storagePasswordTimer.Tick+=(_,_)=>HideStoragePassword();_storagePasswordTimer.Start();StoragePasswordVisibleBox.Focus();StoragePasswordVisibleBox.CaretIndex=StoragePasswordVisibleBox.Text.Length;
  }
  catch(Exception ex){Notify(ex.Message,true);}
  finally{_storagePasswordBusy=false;StoragePasswordToggleButton.IsEnabled=true;}
 }

 private string StoragePasswordValue()
 {
  if(!_storagePasswordShowing)return StoragePasswordBox.Password;
  return _storagePasswordShowingSavedValue&&StoragePasswordVisibleBox.Text==_storagePasswordInitialValue?"":StoragePasswordVisibleBox.Text;
 }

 private void HideStoragePassword()
 {
  if(!_storagePasswordShowing)return;
  _storagePasswordTimer?.Stop();
  if(!_storagePasswordShowingSavedValue||StoragePasswordVisibleBox.Text!=_storagePasswordInitialValue)StoragePasswordBox.Password=StoragePasswordVisibleBox.Text;
  StoragePasswordVisibleBox.Clear();StoragePasswordVisibleBox.Visibility=Visibility.Collapsed;StoragePasswordBox.Visibility=Visibility.Visible;StoragePasswordToggleButton.Content="显示";_storagePasswordShowing=false;_storagePasswordShowingSavedValue=false;_storagePasswordInitialValue="";
 }

 private void ResetStoragePasswordEditor()
 {
  _storagePasswordTimer?.Stop();StoragePasswordVisibleBox.Clear();StoragePasswordVisibleBox.Visibility=Visibility.Collapsed;StoragePasswordBox.Visibility=Visibility.Visible;StoragePasswordToggleButton.Content="显示";StoragePasswordToggleButton.IsEnabled=true;_storagePasswordShowing=false;_storagePasswordShowingSavedValue=false;_storagePasswordInitialValue="";
 }
}
