"""Finish only missing storage junctions after an interrupted local cutover."""
import json,os,re,subprocess
from pathlib import Path

def repair_storage_junctions(root:Path)->bool:
 marker=root/'.runtime/storage-layout.json'
 if not marker.exists():return False
 v=json.loads(marker.read_text(encoding='utf-8'));op=v.get('operation');target=Path(v.get('target_root',''))
 if v.get('version')!=1 or not isinstance(op,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',op) or not target.is_absolute() or target.drive.startswith('\\\\'):raise ValueError('Invalid local storage layout')
 repaired=False
 for rel in ('data','.runtime/maintenance'):
  source=root/rel;dest=target/rel;retired=source.with_name(source.name+'.before-'+op)
  if os.path.lexists(source):
   actual=source.resolve()
   if v.get('activated') is True and actual!=dest.resolve():raise ValueError('Activated storage must remain on its relocated volume')
   if actual not in (source.absolute(),dest.resolve()):raise ValueError('Unexpected storage junction target')
   if v.get('activated') is True and not dest.is_dir():raise ValueError('Relocated storage volume is unavailable')
   continue
  if not retired.is_dir() and v.get('activated') is not True:continue
  if not dest.is_dir():raise ValueError('Relocated storage volume is unavailable; original remains protected')
  for name in ('email_agent.db','categories.db'):
   p=target/'data'/name
   with p.open('rb') as f:
    if f.read(16)!=b'SQLite format 3\0':raise ValueError('Verified existing database required before storage repair')
  if os.name=='nt':
   quote=lambda p:"'"+str(p).replace("'","''")+"'"
   subprocess.run(['powershell.exe','-NoProfile','-Command','New-Item -ItemType Junction -Path '+quote(source)+' -Target '+quote(dest)+' | Out-Null'],check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
  else:source.symlink_to(dest,target_is_directory=True)
  repaired=True
 return repaired
