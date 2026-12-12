Set-StrictMode -Version Latest
if (-not ('PostmarkMonitorCredential' -as [type])) {
 Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
public static class PostmarkMonitorCredential {
 [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] struct Credential {
  public uint Flags,Type; public string TargetName,Comment;
  public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
  public uint CredentialBlobSize; public IntPtr CredentialBlob;
  public uint Persist,AttributeCount; public IntPtr Attributes;
  public string TargetAlias,UserName;
 }
 [DllImport("advapi32.dll",EntryPoint="CredWriteW",CharSet=CharSet.Unicode,SetLastError=true)]
 static extern bool WriteNative(ref Credential value,uint flags);
 [DllImport("advapi32.dll",EntryPoint="CredReadW",CharSet=CharSet.Unicode,SetLastError=true)]
 static extern bool ReadNative(string target,uint type,uint flags,out IntPtr value);
 [DllImport("advapi32.dll")] static extern void CredFree(IntPtr value);
 [DllImport("advapi32.dll",EntryPoint="CredDeleteW",CharSet=CharSet.Unicode,SetLastError=true)]
 static extern bool DeleteNative(string target,uint type,uint flags);
 public static void Save(string target,string secret) {
  byte[] bytes=Encoding.UTF8.GetBytes(secret); IntPtr blob=Marshal.AllocHGlobal(bytes.Length);
  try {
   Marshal.Copy(bytes,0,blob,bytes.Length);
   var value=new Credential {Type=1,TargetName=target,UserName="adam:monitor-readonly",Persist=2,CredentialBlobSize=(uint)bytes.Length,CredentialBlob=blob};
   if(!WriteNative(ref value,0)) throw new Win32Exception(Marshal.GetLastWin32Error());
  } finally { for(int i=0;i<bytes.Length;i++) Marshal.WriteByte(blob,i,0);Marshal.FreeHGlobal(blob);Array.Clear(bytes,0,bytes.Length); }
 }
 public static string Read(string target) {
  IntPtr value;
  if(!ReadNative(target,1,0,out value)) throw new Win32Exception(Marshal.GetLastWin32Error());
  try {var c=(Credential)Marshal.PtrToStructure(value,typeof(Credential));byte[] bytes=new byte[c.CredentialBlobSize];Marshal.Copy(c.CredentialBlob,bytes,0,bytes.Length);try{return Encoding.UTF8.GetString(bytes);}finally{Array.Clear(bytes,0,bytes.Length);}}
  finally {CredFree(value);}
 }
 public static void Remove(string target) {if(!DeleteNative(target,1,0) && Marshal.GetLastWin32Error()!=1168)throw new Win32Exception(Marshal.GetLastWin32Error());}
}
'@
}
function Get-MonitorCredentialTarget([string]$Origin) {
 $uri=[Uri]$Origin
 if($uri.Scheme -notin @('http','https') -or -not $uri.Host.EndsWith('.ts.net') -or $uri.AbsolutePath -ne '/' -or $uri.UserInfo -or $uri.Query -or $uri.Fragment){throw 'Use the exact private Tailscale server origin'}
 return 'Postmark/ServerMonitor/'+$Origin.TrimEnd('/')
}
function Set-MonitorCredential([string]$Origin,[string]$Token) {
 if($Token -cnotmatch '^[0-9a-f]{64}$'){throw 'Invalid monitor credential'}
 [PostmarkMonitorCredential]::Save((Get-MonitorCredentialTarget $Origin),$Token)
}
function Get-MonitorCredential([string]$Origin) {return [PostmarkMonitorCredential]::Read((Get-MonitorCredentialTarget $Origin))}
function Get-MonitorView($Data,[bool]$Failed=$false) {
 $now=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0
 if($Failed -or -not $Data -or [Math]::Abs($now-[double]$Data.observed_at) -gt 20 -or $Data.state -notin @('running','idle','stopped')){return [pscustomobject]@{state='unreachable';active=@()}}
 $active=@($Data.active|Where-Object {$_.lease_until -gt $now})
 $state=if($active.Count){'running'}elseif($Data.state -eq 'running'){'idle'}else{$Data.state}
 return [pscustomobject]@{state=$state;active=$active}
}
Export-ModuleMember -Function Get-MonitorCredentialTarget,Set-MonitorCredential,Get-MonitorCredential,Get-MonitorView
