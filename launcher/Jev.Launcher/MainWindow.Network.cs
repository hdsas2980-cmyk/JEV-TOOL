using System;
using System.Linq;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
namespace Jev.Launcher;
public partial class MainWindow
{
 private void AppendNetworkControls()
 {
  if(!_editors.TryGetValue("JEV_HOST",out var field)||field is not TextBox host)return;
  var panel=new StackPanel();
  var toggle=new CheckBox{Content="允许外部访问（局域网）",IsChecked=ExternalAccessPolicy.IsExternal(host.Text),IsEnabled=host.IsEnabled,FontSize=14,FontWeight=FontWeights.SemiBold};
  var detail=new TextBlock{FontSize=11,Foreground=(Brush)FindResource("Muted"),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,8,0,0)};
  var busy=false;
  void UpdateDescription(){detail.Text=ExternalAccessPolicy.IsExternal(host.Text)?"外部监听："+host.Text+"。保存并重启后生效，仍须用户名密码/JWT。防火墙须仅放行可信网段，不会自动修改防火墙。":"仅本机访问：127.0.0.1。NX若运行在其他机器，请启用外部访问。";}
  toggle.Click+=(_,_)=>{
   if(busy)return;var enabled=toggle.IsChecked==true;
   if(enabled&&_editors.TryGetValue("JEV_DEPLOYMENT_PROFILE",out var control)&&control is ComboBox profile&&profile.SelectedItem is ComboBoxItem selected&&(string)selected.Tag=="development"){
    if(MessageBox.Show(this,"开发模式仅允许本机访问。是否同时将部署模式切换为生产，并启用外部监听？仍需保存设置和重启服务，不会关闭JWT鉴权或修改防火墙。","启用外部访问",MessageBoxButton.OKCancel,MessageBoxImage.Question)!=MessageBoxResult.OK){toggle.IsChecked=false;return;}
    profile.SelectedItem=profile.Items.Cast<ComboBoxItem>().First(x=>(string)x.Tag=="production");
   }
   host.Text=ExternalAccessPolicy.HostFor(enabled);UpdateDescription();
  };
  host.TextChanged+=(_,_)=>{busy=true;toggle.IsChecked=ExternalAccessPolicy.IsExternal(host.Text);busy=false;UpdateDescription();};
  panel.Children.Add(toggle);panel.Children.Add(detail);
  try{
   var addresses=NetworkInterface.GetAllNetworkInterfaces().Where(n=>n.OperationalStatus==OperationalStatus.Up&&n.NetworkInterfaceType!=NetworkInterfaceType.Loopback)
    .SelectMany(n=>n.GetIPProperties().UnicastAddresses).Where(a=>a.Address.AddressFamily==AddressFamily.InterNetwork).Select(a=>a.Address.ToString()).Distinct();
   panel.Children.Add(new TextBlock{Text="本机 IPv4："+string.Join(" · ",addresses),FontSize=11,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,6,0,0)});
  }catch(NetworkInformationException){/* Address hints must never block settings. */}
  UpdateDescription();SettingFields.Children.Insert(0,SettingCard(panel));
 }
}
