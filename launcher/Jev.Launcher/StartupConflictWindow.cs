using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
namespace Jev.Launcher;

internal sealed class StartupConflictWindow : Window
{
 private readonly TextBlock _detail=new(){TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,12,0,18)};
 private readonly WrapPanel _buttons=new();
 private readonly System.Collections.Generic.IReadOnlyList<HostProcess> _processes;
 private bool _acting,_allowClose;
 private void Finish(){_allowClose=true;Close();}
 public bool Retry {get;private set;}
 public StartupConflictWindow(System.Collections.Generic.IReadOnlyList<HostProcess> processes){
  Closing+=(_,e)=>{if(_acting&&!_allowClose)e.Cancel=true;};
  _processes=processes;Title="JEV 已在运行";Width=720;SizeToContent=SizeToContent.Height;WindowStartupLocation=WindowStartupLocation.CenterScreen;ResizeMode=ResizeMode.NoResize;
  var panel=new StackPanel{Margin=new Thickness(24)};Content=panel;panel.Children.Add(new TextBlock{Text="请先退出旧版本",FontSize=22,FontWeight=FontWeights.SemiBold});
  _detail.Text="同一主机只允许一个JEV版本运行，不能通过更换端口绕过。\n\n"+(processes.Count==0?"另一控制台正在启动或关闭，请稍后重试。":string.Join("\n",processes.Select(p=>$"PID {p.Pid} · {p.Kind}\n{p.Image}")));panel.Children.Add(_detail);panel.Children.Add(_buttons);
  Add("取消启动",()=>{Finish();return Task.CompletedTask;});
  Add("先停止旧版本，退出本次启动",()=>{MessageBox.Show(this,"请在旧版控制台选择“退出JEV”，确认服务停止后再启动新版本。","JEV");Finish();return Task.CompletedTask;});
  if(processes.Count>0&&processes.All(p=>p.Verified))Add("强制关闭旧进程…",async()=>{
   if(MessageBox.Show(this,"强制关闭上述旧JEV进程？可能中断采集或业务提交，目标状态不确定时不要重复投递。\n将按PID、路径和创建时间重新核验，不结束其他程序。","强制关闭旧版本",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return;
   foreach(var p in _processes.OrderBy(p=>p.Kind=="runtime"?0:1))await HostInstancePolicy.ForceExactAsync(p);Retry=true;Finish();
  });
 }
 private void Add(string label,Func<Task> action){var button=new Button{Content=label,Margin=new Thickness(0,0,8,0)};button.Click+=async(_,_)=>{_acting=true;_buttons.IsEnabled=false;try{await action();}catch(Exception ex){_detail.Text=ex.Message;}finally{_acting=false;_buttons.IsEnabled=true;}};_buttons.Children.Add(button);}
}
