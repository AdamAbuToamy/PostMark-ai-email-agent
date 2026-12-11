"""No network inference: native locks, credential privacy, paths and restart decisions."""
import json,os,sqlite3,subprocess,sys,tempfile,time,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from email_agent.application.runtime_recovery import RecoveryPolicy
from email_agent.infrastructure import file_lock
from email_agent.infrastructure.private_files import is_private,make_private
from email_agent.infrastructure.runtime_paths import project_root
from email_agent.infrastructure.runtime_host import may_stop,command


class NativeRuntimeTests(unittest.TestCase):
 def test_context_and_cwd_do_not_select_a_different_mailbox(self):
  with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'EMAIL_AGENT_PROJECT_ROOT':folder}):self.assertEqual(project_root(),Path(folder).resolve())
 @unittest.skipUnless(os.name=='nt','Windows local runtime boundary')
 def test_windows_rejects_a_live_wsl_data_root_before_opening_sqlite(self):
  with patch.dict(os.environ,{'EMAIL_AGENT_PROJECT_ROOT':r'\\wsl.localhost\Ubuntu\home\adam\email-agent'}):
   with self.assertRaises(ValueError):project_root()
 def test_lock_excludes_another_process_and_is_released_on_process_exit(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'lock'
   script="from email_agent.infrastructure import file_lock; import os,sys,time; f=open(sys.argv[1],'a+'); file_lock.flock(f,file_lock.LOCK_EX|file_lock.LOCK_NB); print('LOCKED '+str(os.getpid()),flush=True); time.sleep(60)"
   child=subprocess.Popen([sys.executable,'-X','utf8','-c',script,str(path)],stdout=subprocess.PIPE,text=True)
   try:
    ready=child.stdout.readline().strip().split();self.assertEqual(ready[0],'LOCKED');actual_pid=int(ready[1])
    with path.open('a+') as handle:
     with self.assertRaises(BlockingIOError):file_lock.flock(handle,file_lock.LOCK_EX|file_lock.LOCK_NB)
    import signal
    os.kill(actual_pid,signal.SIGTERM);child.wait(timeout=10)
    with path.open('a+') as handle:file_lock.flock(handle,file_lock.LOCK_EX|file_lock.LOCK_NB);file_lock.flock(handle,file_lock.LOCK_UN)
   finally:
    if child.poll() is None:child.terminate();child.wait(timeout=10)
    child.stdout.close()
 def test_private_tokens_use_platform_security(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'token';path.write_text('synthetic');make_private(path);self.assertTrue(is_private(path))
 def test_waiting_offline_or_for_quota_is_not_a_reason_to_restart(self):
  policy=RecoveryPolicy()
  report={'workers':{'provider:fixture':{'heartbeat_at':1000,'phase':'waiting_capacity'}}}
  self.assertFalse(policy.restart_required(1001,0,report))
 def test_slow_start_and_transient_ui_timeout_do_not_restart(self):
  policy=RecoveryPolicy(cold_start_grace=180);self.assertFalse(policy.restart_required(100,0,None));self.assertFalse(policy.restart_required(200,0,None));self.assertTrue(policy.restart_required(281,0,None))
  self.assertFalse(policy.restart_required(282,0,{'workers':{'provider:fixture':{'heartbeat_at':281}}}))
 def test_stalled_all_provider_loops_need_recovery_but_one_live_lane_prevents_it(self):
  policy=RecoveryPolicy()
  self.assertTrue(policy.restart_required(700,0,{'workers':{'provider:a':{'heartbeat_at':0}}}))
  self.assertFalse(policy.restart_required(700,0,{'workers':{'provider:a':{'heartbeat_at':0},'provider:b':{'heartbeat_at':699}}}))
 def test_live_model_lease_blocks_restart_even_when_health_is_stale(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'data').mkdir()
   with closing(sqlite3.connect(root/'data/email_agent.db')) as db,db:
    db.execute('CREATE TABLE hybrid_attempts(status,lease_until,created_at)');db.execute('CREATE TABLE tag_batch_leases(expires)')
    db.execute('INSERT INTO hybrid_attempts VALUES(?,?,?)',('running',time.time()+60,time.time()))
   self.assertFalse(may_stop(root))
   with closing(sqlite3.connect(root/'data/email_agent.db')) as db,db:db.execute('UPDATE hybrid_attempts SET lease_until=1')
   self.assertTrue(may_stop(root))
   with closing(sqlite3.connect(root/'data/email_agent.db')) as db,db:db.execute('INSERT INTO tag_batch_leases VALUES(?)',(time.time()+60,))
   self.assertFalse(may_stop(root))
 def test_host_launch_uses_one_native_worker_and_utf8(self):
  args=command(Path('.'),8000);self.assertEqual(args[0],sys.executable);self.assertIn('utf8',args);self.assertEqual(args[args.index('--workers')+1],'1')
 @unittest.skipUnless(os.name=='nt','Native Windows resource adapter')
 def test_windows_resource_snapshot_has_real_memory_and_no_proc_dependency(self):
  from email_agent.infrastructure.ai.resource_monitor import ResourceMonitor
  value=ResourceMonitor().snapshot();self.assertEqual(value['scope'],'Windows native');self.assertGreater(value['host_total_bytes'],0);self.assertGreater(value['backend_rss_bytes'],0)

class AccessoryTests(unittest.TestCase):
 def test_attachment_parser_retains_unicode_and_resource_limits(self):
  from email_agent.infrastructure.attachment_text import extract_local
  self.assertEqual(extract_local('Synthetic שלום عربي'.encode('utf-8'),'text/plain'),'Synthetic שלום عربي')
  with self.assertRaises(ValueError):extract_local(b'x'*(512*1024+1),'text/plain')
 def test_native_health_reports_host_without_opening_personal_mail(self):
  from email_agent.api.app import create_app
  from email_agent.infrastructure.database.message_repository import SQLiteMessageRepository
  from fastapi.testclient import TestClient
  with tempfile.TemporaryDirectory() as folder:
   app=create_app(SQLiteMessageRepository(Path(folder)/'data/email_agent.db'))
   client=TestClient(app,client=('127.0.0.1',1234))
   response=client.get('/api/runtime/health');self.assertEqual(response.status_code,200)
   self.assertEqual(response.json()['pid'],os.getpid());self.assertEqual(response.json()['workers'],{})

class OwnershipTests(unittest.TestCase):
 def test_another_server_is_preserved_and_native_host_waits_for_handoff(self):
  import socket
  from email_agent.infrastructure.runtime_host import run
  with tempfile.TemporaryDirectory() as folder,socket.socket() as listener:
   root=Path(folder);(root/'data').mkdir();(root/'.runtime').mkdir()
   for name in ('email_agent.db','categories.db'):(root/'data'/name).touch()
   (root/'.runtime/migration-ready.json').write_text(json.dumps({'status':'verified','migration_id':'fixture'}))
   listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1]
   with patch('email_agent.infrastructure.runtime_host.time.sleep',side_effect=KeyboardInterrupt),patch('email_agent.infrastructure.runtime_host.subprocess.Popen') as launch:
    run(root,port)
   launch.assert_not_called()
   self.assertEqual(json.loads((root/'.runtime/host-status.json').read_text())['state'],'waiting_for_port_handoff')

class TimerTests(unittest.TestCase):
 def test_owned_periodic_job_is_not_duplicated_and_resumes_saved_due_time(self):
  from email_agent.infrastructure.runtime_jobs import PeriodicWorkers
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'.runtime').mkdir();child=Mock(pid=12);child.poll.return_value=None
   with patch('email_agent.infrastructure.runtime_jobs.subprocess.Popen',return_value=child) as launch:
    timer=PeriodicWorkers(root,['organizer'],lambda _:None);timer.tick(100,False);launch.assert_not_called()
    timer.tick(100,True);timer.tick(101,True);self.assertEqual(launch.call_count,1)
    child.poll.return_value=0;timer.tick(102,True);self.assertEqual(launch.call_count,1)
    restored=PeriodicWorkers(root,['organizer'],lambda _:None);restored.tick(131,True);self.assertEqual(launch.call_count,1)
    restored.tick(132,True);self.assertEqual(launch.call_count,2)
 def test_background_jobs_are_a_closed_list_not_commands_from_mail(self):
  from email_agent.infrastructure.runtime_jobs import PeriodicWorkers
  with self.assertRaises(ValueError):PeriodicWorkers(Path('.'),['arbitrary-exec'],lambda _:None)

class NativeStopTests(unittest.TestCase):
 @unittest.skipUnless(os.name=='nt','Windows redirector process tree')
 def test_idle_stop_closes_the_owned_python_redirector_and_child(self):
  from email_agent.infrastructure.runtime_host import stop_idle
  import psutil
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'data').mkdir()
   with closing(sqlite3.connect(root/'data/email_agent.db')) as db,db:
    db.execute('CREATE TABLE hybrid_attempts(status,lease_until,created_at)');db.execute('CREATE TABLE tag_batch_leases(account_id TEXT PRIMARY KEY,owner,expires)')
   child=subprocess.Popen([sys.executable,'-u','-c','import os,time; print(os.getpid(),flush=True); time.sleep(60)'],stdout=subprocess.PIPE,text=True)
   actual=int(child.stdout.readline())
   try:
    self.assertTrue(stop_idle(child,root));self.assertIsNotNone(child.poll())
    self.assertFalse(psutil.pid_exists(actual))
   finally:
    if child.poll() is None:child.terminate();child.wait(timeout=10)
    child.stdout.close()

class NativeSnapshotReferenceTests(unittest.TestCase):
 @unittest.skipUnless(os.name=='nt','Native handle sharing checks')
 def test_open_handle_blocks_snapshot_retirement_without_admin_process_access(self):
  from email_agent.infrastructure.database.snapshot_registry import open_references
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'owned.db';path.write_bytes(b'synthetic')
   with path.open('rb') as held:self.assertTrue(open_references(path))
   self.assertEqual(open_references(path),[])


def disk_tmp():
 base=Path(__file__).resolve().parents[1]/'.runtime/maintenance/test-native-recovery'
 base.mkdir(parents=True,exist_ok=True,mode=0o700)
 return tempfile.TemporaryDirectory(dir=base)

class RecoveryPathTests(unittest.TestCase):
 def test_verified_foreign_recovery_is_rebound_and_remains_counted(self):
  from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,identity
  from email_agent.infrastructure.database.native_snapshot_handoff import import_recovery
  with disk_tmp() as folder:
   root=Path(folder).resolve();(root/'data').mkdir();source=root/'data/origin.db'
   with closing(sqlite3.connect(source)) as db,db:db.execute('CREATE TABLE evidence(id)');db.execute('INSERT INTO evidence VALUES(1)')
   registry=SnapshotRegistry(root,reference_check=lambda _:[],dependency_check=lambda _:False)
   row=registry.capture(source,'native-runtime-migration','synthetic-handoff:verified-export');registry.finalize([row['id']]);row=registry.archive(row['id'])
   archive=Path(row['archive']);expected=identity(archive)
   for field in ('path','archive'):row[field]='/mnt/c/synthetic-runtime/'+Path(row[field]).relative_to(root).as_posix()
   row['identity']['device']=99999;row['archive_identity']['device']=99999;registry._save(row)
   ready=dict(status='verified',migration_id='synthetic-handoff',recovery_operation='synthetic-handoff:verified-export',linux_destination='/mnt/c/synthetic-runtime',captures=[row['id']])
   (root/'.runtime/migration-ready.json').write_text(json.dumps(ready))
   (root/'.runtime/migration-transfer.json').write_text(json.dumps(dict(status='activated_and_verified',operation='synthetic-handoff')))
   self.assertTrue(import_recovery(root));saved=registry.records()[0]
   self.assertEqual(saved['archive'],str(archive));self.assertEqual(saved['archive_identity'],expected)
   self.assertEqual(saved['foreign_recovery_identity']['identity']['device'],99999)
   self.assertGreater(registry.completed_bytes(),0);self.assertTrue(import_recovery(root))
 def test_unfinished_handoff_does_not_adopt_foreign_records(self):
  from email_agent.infrastructure.database.native_snapshot_handoff import import_recovery
  with disk_tmp() as folder:self.assertFalse(import_recovery(Path(folder)))

class RecoveryFenceTests(unittest.TestCase):
 def test_recovery_fence_excludes_new_batches_and_releases_only_its_owner(self):
  from email_agent.infrastructure.runtime_host import reserve_stop,release_stop
  with disk_tmp() as folder:
   root=Path(folder);(root/'data').mkdir()
   with closing(sqlite3.connect(root/'data/email_agent.db')) as db,db:
    db.execute('CREATE TABLE hybrid_attempts(status,lease_until,created_at)');db.execute('CREATE TABLE tag_batch_leases(account_id TEXT PRIMARY KEY,owner,expires)')
   self.assertTrue(reserve_stop(root,'owned'));self.assertFalse(reserve_stop(root,'other'))
   release_stop(root,'other');self.assertFalse(reserve_stop(root,'other'))
   release_stop(root,'owned');self.assertTrue(reserve_stop(root,'other'));release_stop(root,'other')

class ExportPromotionTests(unittest.TestCase):
 def test_registered_compressed_export_restores_and_promotes_without_overwriting(self):
  import importlib.util,email_agent
  from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum
  installation=Path(email_agent.__file__).resolve().parents[2]
  script=installation/'scripts/snapshot_storage.py';exporter=installation/'scripts/migrate_native_runtime.py'
  spec=importlib.util.spec_from_file_location('synthetic_handoff',exporter);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  with disk_tmp() as folder:
   root=Path(folder).resolve();(root/'data').mkdir();source=root/'data/original.db'
   with closing(sqlite3.connect(source)) as db,db:db.execute('CREATE TABLE saved(value)');db.execute("INSERT INTO saved VALUES('committed evidence')")
   registry=SnapshotRegistry(root,reference_check=lambda _:[],dependency_check=lambda _:False);row=registry.capture(source,'fixture','verified-export');registry.finalize([row['id']]);registry.archive(row['id'])
   staged=root/'.runtime/maintenance/promote/restored.db';env=dict(os.environ);env.pop('PYTHONPATH',None)
   restored=subprocess.run([sys.executable,'-X','utf8',str(script),'restore','--project',str(root),'--id',row['id'],'--output',str(staged)],cwd=root,env=env,capture_output=True,text=True,timeout=20)
   self.assertEqual(restored.returncode,0,restored.stderr)
   target=root/'data/native.db';module.promote_verified(staged,target,row['sha256'])
   self.assertEqual(checksum(target),row['sha256']);self.assertFalse(staged.exists())
   with closing(sqlite3.connect(target)) as db:self.assertEqual(db.execute('SELECT value FROM saved').fetchone()[0],'committed evidence')
   with self.assertRaises(ValueError):module.promote_verified(staged,target,row['sha256'])
   self.assertTrue(Path(row['path']+'.recovery.gz').exists());self.assertTrue(source.exists())

class BrowserPipeTests(unittest.TestCase):
 @unittest.skipUnless(os.name=='nt','Windows anonymous pipe readiness')
 def test_isolated_worker_stdout_is_readable_without_posix_selectors(self):
  from email_agent.infrastructure.http.website_browser import _WindowsPipeSelector
  child=subprocess.Popen([sys.executable,'-u','-c',"import time; print('synthetic protocol',flush=True); time.sleep(.1)"],stdout=subprocess.PIPE)
  selector=_WindowsPipeSelector();selector.register(child.stdout)
  try:
   self.assertTrue(selector.select(5));self.assertEqual(os.read(child.stdout.fileno(),65536).strip(),b'synthetic protocol');child.wait(timeout=5)
  finally:
   if child.poll() is None:child.terminate();child.wait(timeout=5)
   child.stdout.close();selector.close()
