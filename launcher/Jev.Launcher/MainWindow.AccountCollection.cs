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
}
