using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
namespace Jev.Launcher;
public partial class MainWindow
{
 private Task<JsonElement> ReadSettingsForNavigation(bool force=false)=>_client.ReadSettingsAsync(force);
 private Task<JsonElement> ReadDataForNavigation(bool force=false)=>_client.ReadDataStatusAsync(force);
 private readonly NavigationEpoch _navigation=new();
 private bool _settingsLoading,_dataLoading;
 private long EnterPage(string page){_settingsLoading=false;_dataLoading=false;return _navigation.Enter(page);}
 private Dictionary<string,string> ReadSettingEditors()=>_editors.ToDictionary(p=>p.Key,p=>p.Value switch {PasswordBox password=>CurrentSecretValue(p.Key,password),ComboBox box=>(string)((ComboBoxItem)box.SelectedItem).Tag,TextBox text=>text.Text,_=>""});
 private bool ValuesChanged(Dictionary<string,string> values)
 {
  if(_configuration==null)return false;
  var saved=values.Keys.ToDictionary(key=>key,key=>DataSettingValue(key));
  var secrets=_configuration.Value.GetProperty("items").EnumerateArray().Where(item=>Text(item,"kind")=="secret").Select(item=>Text(item,"key")).ToHashSet(StringComparer.Ordinal);
  return DirtyValuePolicy.HasChanges(values,saved,secrets);
 }
 private bool HasPendingSettings()=>!_settingsLoading&&_configuration!=null&&(ValuesChanged(ReadSettingEditors())||HasPendingAccount());
 private Dictionary<string,string> DataFormValues()=>new()
 {
  ["JEV_STORAGE_TARGET"]=StorageTarget(),["JEV_STORAGE_HOST"]=StorageHostBox.Text,["JEV_STORAGE_PORT"]=StoragePortBox.Text,
  ["JEV_STORAGE_DATABASE"]=StorageDatabaseBox.Text,["JEV_STORAGE_USERNAME"]=StorageUsernameBox.Text,["JEV_STORAGE_PASSWORD"]=StoragePasswordValue(),
  ["JEV_STORAGE_TLS_CA"]=StorageTlsCaBox.Text,["JEV_STORAGE_BACKUP_TOOL"]=StorageBackupToolBox.Text,
  ["JEV_BACKUP_ENABLED"]=BackupEnabledCheck.IsChecked==true?"true":"false",["JEV_BACKUP_INTERVAL_HOURS"]=BackupIntervalBox.Text,
  ["JEV_BACKUP_INCLUDE_CACHE"]=BackupIncludeCacheCheck.IsChecked==true?"true":"false",
 };
 private bool HasPendingData()=>!_dataLoading&&_dataState!=null&&ValuesChanged(DataFormValues());
 private bool ConfirmNavigationLoss(bool data=false,bool settings=false,bool discard=true)
 {
  if(_dataBusy||_settingsBusy){Notify("正在保存或维护数据，完成后可切换页面。",true);return false;}
  bool pending=(data&&HasPendingData())||(settings&&HasPendingSettings());
  if(!pending)return true;
  if(MessageBox.Show(this,"有未保存的修改。是否放弃这些修改并继续？\n选择“取消”可返回原页面继续编辑。","未保存的修改",MessageBoxButton.OKCancel,MessageBoxImage.Warning)!=MessageBoxResult.OK)return false;
  if(discard){if(data)RenderDataSettings();if(settings){ClearSecretEditors();_editors.Clear();ClearAccountEditors();}}
  return true;
 }
 private void RestoreOtherDataSection(Dictionary<string,string> before,bool connectionSaved)
 {
  if(connectionSaved){BackupEnabledCheck.IsChecked=before["JEV_BACKUP_ENABLED"]=="true";BackupIntervalBox.Text=before["JEV_BACKUP_INTERVAL_HOURS"];BackupIncludeCacheCheck.IsChecked=before["JEV_BACKUP_INCLUDE_CACHE"]=="true";return;}
  var target=before["JEV_STORAGE_TARGET"];StorageSqliteChoice.IsChecked=target=="sqlite";StorageMssqlChoice.IsChecked=target=="mssql";StorageMysqlChoice.IsChecked=target=="mysql";
  StorageHostBox.Text=before["JEV_STORAGE_HOST"];StoragePortBox.Text=before["JEV_STORAGE_PORT"];StorageDatabaseBox.Text=before["JEV_STORAGE_DATABASE"];StorageUsernameBox.Text=before["JEV_STORAGE_USERNAME"];
  StoragePasswordBox.Password=before["JEV_STORAGE_PASSWORD"];StorageTlsCaBox.Text=before["JEV_STORAGE_TLS_CA"];StorageBackupToolBox.Text=before["JEV_STORAGE_BACKUP_TOOL"];UpdateStorageTargetVisibility();
 }
}
