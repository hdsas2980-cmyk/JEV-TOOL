namespace Jev.Launcher;
// A read result may update controls only for the navigation that requested it.
public sealed class NavigationEpoch
{
 public long Version { get; private set; }
 public string Page { get; private set; }="service";
 public long Enter(string page){Page=page;return ++Version;}
 public bool IsCurrent(long version,string page)=>Version==version&&Page==page;
}
