using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;

namespace Jev.Launcher;

public partial class MainWindow
{
 private TextBox? _accountUsername;
 private PasswordBox? _newPassword,_confirmPassword;
 private readonly List<(PasswordBox Password,TextBox Visible,Button Toggle)> _accountSecrets=new();
 private int _accountRevision;
 private string _accountOriginalUsername="";
 private bool HasPendingAccount()=>_group=="system"&&(_newPassword?.Password.Length>0||_confirmPassword?.Password.Length>0||(_accountUsername!=null&&_accountUsername.Text!=_accountOriginalUsername));
 private void ClearAccountEditors(){foreach(var pair in _accountSecrets){pair.Password.Clear();pair.Visible.Clear();} _accountSecrets.Clear();_accountUsername=null;_newPassword=null;_confirmPassword=null;}
 private void HideAccountSecrets(){foreach(var pair in _accountSecrets){if(pair.Visible.Visibility==Visibility.Visible)pair.Password.Password=pair.Visible.Text;pair.Visible.Visibility=Visibility.Collapsed;pair.Visible.Clear();pair.Password.Visibility=Visibility.Visible;pair.Toggle.Content="显示";}}
 private Border SettingCard(UIElement content)=>new(){Background=Brushes.White,Padding=new Thickness(14),CornerRadius=new CornerRadius(6),Child=content,Margin=new Thickness(0,0,0,8)};
 private StackPanel AccountField(string label,UIElement control){var panel=new StackPanel{Margin=new Thickness(0,0,12,10)};panel.Children.Add(new TextBlock{Text=label,FontWeight=FontWeights.SemiBold,Margin=new Thickness(0,0,0,7)});panel.Children.Add(control);return panel;}
 private Grid NewPasswordEditor(string label,out PasswordBox password){
  password=new PasswordBox{MaxLength=256};var box=password;var visible=new TextBox{Visibility=Visibility.Collapsed,MaxLength=256};var toggle=new Button{Content="显示",MinWidth=60,Margin=new Thickness(8,0,0,0)};
  var fields=new Grid();fields.Children.Add(box);fields.Children.Add(visible);
  var grid=new Grid();grid.ColumnDefinitions.Add(new ColumnDefinition());grid.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});grid.Children.Add(fields);Grid.SetColumn(toggle,1);grid.Children.Add(toggle);
  toggle.Click+=(_,_)=>{if(visible.Visibility==Visibility.Visible){box.Password=visible.Text;visible.Visibility=Visibility.Collapsed;visible.Clear();box.Visibility=Visibility.Visible;toggle.Content="显示";}else{visible.Text=box.Password;box.Visibility=Visibility.Collapsed;visible.Visibility=Visibility.Visible;toggle.Content="隐藏";}};
  visible.TextChanged+=(_,_)=>{if(visible.Visibility==Visibility.Visible)box.Password=visible.Text;};
  System.Windows.Automation.AutomationProperties.SetName(box,label);System.Windows.Automation.AutomationProperties.SetName(visible,label+"（明文）");System.Windows.Automation.AutomationProperties.SetName(toggle,label+"显示或隐藏");
  _accountSecrets.Add((box,visible,toggle));return grid;
 }
 private void AppendAccountControls(){
  if(_configuration==null||!_configuration.Value.TryGetProperty("account",out var account))return;
  ClearAccountEditors();_accountRevision=account.GetProperty("revision").GetInt32();_accountOriginalUsername=Text(account,"username","admin");
  var panel=new StackPanel();panel.Children.Add(new TextBlock{Text=account.GetProperty("configured").GetBoolean()?"账户与密码重置":"设置首次登录账户",FontSize=16,FontWeight=FontWeights.SemiBold,Margin=new Thickness(0,0,0,12)});
  _accountUsername=new TextBox{Text=_accountOriginalUsername,MaxLength=64};System.Windows.Automation.AutomationProperties.SetName(_accountUsername,"登录用户名");panel.Children.Add(AccountField("登录用户名",_accountUsername));
  var columns=new UniformGrid{Columns=2};columns.Children.Add(AccountField("新密码（至少8位）",NewPasswordEditor("新密码",out var first)));_newPassword=first;
  columns.Children.Add(AccountField("确认新密码",NewPasswordEditor("确认新密码",out var second)));_confirmPassword=second;panel.Children.Add(columns);
  var reset=new Button{Content="重置密码",HorizontalAlignment=HorizontalAlignment.Left,MinWidth=110};reset.Click+=async(_,_)=>await ResetAccountAsync();panel.Children.Add(reset);
  panel.Children.Add(new TextBlock{Text="密码须含大写、小写、数字和符号。旧密码不可查看；重置后所有旧JWT立即失效。",FontSize=11,Foreground=(Brush)FindResource("Muted"),Margin=new Thickness(0,9,0,0),TextWrapping=TextWrapping.Wrap});SettingFields.Children.Add(SettingCard(panel));
 }
 private async Task ResetAccountAsync(){
  if(_settingsBusy||_accountUsername==null||_newPassword==null||_confirmPassword==null)return;
  HideAccountSecrets();if(!AccountPasswordPolicy.IsValid(_newPassword.Password)){Notify(AccountPasswordPolicy.Description,true);return;}
  if(_newPassword.Password!=_confirmPassword.Password){Notify("两次输入的新密码不一致。",true);return;}
  if(MessageBox.Show(this,"确认重置登录密码？所有已登录用户及模块调用方的旧JWT立即失效。","重置密码",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return;
  _settingsBusy=true;SettingsPanel.IsEnabled=false;
  try{await _client.DataAsync("auth-reset",new{username=_accountUsername.Text.Trim(),password=_newPassword.Password,confirmation=_confirmPassword.Password,revision=_accountRevision});ClearAccountEditors();_configuration=await _client.ReadSettingsAsync();RenderSettings();Notify("密码已重置，旧令牌已撤销。请重新登录工作台和调用方。");Record("重置登录密码");}
  catch(Exception ex){Notify(ex.Message,true);}finally{_settingsBusy=false;SettingsPanel.IsEnabled=true;}
 }
 private string CollectionEngine(){if(_editors.TryGetValue("JEV_COLLECTION_ENGINE",out var field)&&field is ComboBox box&&box.SelectedItem is ComboBoxItem choice)return (string)choice.Tag;return _configuration?.GetProperty("items").EnumerateArray().Where(item=>Text(item,"key")=="JEV_COLLECTION_ENGINE").Select(item=>Text(item,"value","sqlite")).FirstOrDefault()??"sqlite";}
 private void AppendCollectionControls(){
  var engine=CollectionEngine();var panel=new StackPanel();panel.Children.Add(new TextBlock{Text=engine=="sqlite"?"JEV_SC.db · DingDingAttendanceRecordTable":engine=="mssql"?"JEV_SC.dbo.DingDingAttendanceRecordTable":"JEV_SC.DingDingAttendanceRecordTable",FontFamily=new FontFamily("Consolas"),FontSize=12,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,0,0,10)});
  var actions=new WrapPanel();foreach(var item in new[]{("测试连接","collection-test"),("初始化库和表","collection-initialize"),("查看存储状态","collection-status"),("迁入历史缓存","collection-migrate")}){var button=new Button{Content=item.Item1,Margin=new Thickness(0,0,8,6)};var action=item.Item2;button.Click+=async(_,_)=>await CollectionActionAsync(action);actions.Children.Add(button);}panel.Children.Add(actions);
  panel.Children.Add(new TextBlock{Text="连接测试 → 停止服务 → 初始化 → 保存参数 → 启动服务。初始化不覆盖已有表；保存前校验结构。NX只读此表。",FontSize=11,Foreground=(Brush)FindResource("Muted"),TextWrapping=TextWrapping.Wrap});SettingFields.Children.Add(SettingCard(panel));
 }
 private async Task CollectionActionAsync(string action){
  if(_settingsBusy||_configuration==null)return;
  var confirmed=action is "collection-initialize" or "collection-migrate";
  if(confirmed&&MessageBox.Show(this,action=="collection-migrate"?"将历史采集缓存幂等写入已保存的采集目标，保留原缓存。请确认服务已停止。":"在当前填写的服务器初始化JEV_SC库及采集表？不删除、不覆盖已有表，不切换运行配置。请确认服务已停止。","采集存储",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return;
  _settingsBusy=true;SettingsPanel.IsEnabled=false;Notify("正在执行采集存储操作…");
  try{var values=ReadSettingEditors().Where(x=>x.Key.StartsWith("JEV_COLLECTION_",StringComparison.Ordinal)).ToDictionary(x=>x.Key,x=>x.Value);object? payload=action=="collection-status"?null:new{expected_revision=Text(_configuration.Value,"revision"),values,confirm=confirmed};var result=await _client.DataAsync(action,payload);
   var ready=result.TryGetProperty("ready",out var r)?r.GetBoolean():result.TryGetProperty("connected",out var c)&&c.GetBoolean();var count=result.TryGetProperty("rows",out var n)?$" · {n.GetInt64()} 条记录":"";
   Notify((ready?"成功 · ":"未就绪 · ")+Text(result,"target","")+count+" · "+Text(result,"message",action=="collection-initialize"?"初始化完成，尚未保存切换。":""),!ready);Record("采集存储 · "+action);
  }catch(Exception ex){Notify(ex.Message,true);}finally{_settingsBusy=false;SettingsPanel.IsEnabled=true;}
 }
}
