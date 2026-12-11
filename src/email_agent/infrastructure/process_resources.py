"""Windows jobs constrain only owned parser/browser processes, never user apps."""
import os


def windows_job(pid,memory=None,cpu_seconds=None,single_process=False,kill_on_close=True):
    if os.name!='nt':return None
    import win32api,win32con,win32job
    job=win32job.CreateJobObject(None,'')
    try:
        info=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
        basic=info['BasicLimitInformation'];basic['LimitFlags']=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE if kill_on_close else 0
        if memory is not None:info['ProcessMemoryLimit']=memory;basic['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        if cpu_seconds is not None:basic['PerProcessUserTimeLimit']=int(cpu_seconds*10_000_000);basic['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_PROCESS_TIME
        if single_process:basic['ActiveProcessLimit']=1;basic['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,info)
        process=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,int(pid))
        try:win32job.AssignProcessToJobObject(job,process)
        finally:process.Close()
        return job
    except BaseException:job.Close();raise
