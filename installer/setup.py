"""Build an offline machine-wide x64 MSI from the Rust release and runtime."""
import uuid, subprocess, os, shutil, re
from cabs import cache, cabinet, create, root, Path, m
from msilib import schema,sequence
from concurrent.futures import ProcessPoolExecutor
from release_notes import validate_release_notes

def guid(s):
    return '{'+str(uuid.uuid5(uuid.NAMESPACE_URL,'https://github.com/thedjcody/Voice-AI/rust/'+s)).upper()+'}'

def build():
    assert m.AMD64
    version=re.search(r'^version\s*=\s*"([^"]+)"', (root/'Cargo.toml').read_text(), re.M).group(1)
    validate_release_notes(root, version)
    dest=root/'dist'/f'Voice-AI-{version}-Installer-x64.msi'
    dest.parent.mkdir(exist_ok=True)
    exe=root/'Voice AI Rust.exe'
    assert exe.is_file()
    db=m.init_database(str(dest),schema,'Voice AI (Rust)',guid('product/'+version),version,'Voice AI')
    si=db.GetSummaryInformation(15)
    si.SetProperty(m.PID_WORDCOUNT,2)
    si.SetProperty(m.PID_PAGECOUNT,500)
    si.SetProperty(m.PID_TEMPLATE,'x64;1033')
    si.Persist()
    def add(name,*rows):m.add_data(db,name,list(rows))
    add('Property',('ALLUSERS','1'),('UpgradeCode',guid('upgrade')),('INSTALLLEVEL','1'),('ARPNOMODIFY','1'),('ARPPRODUCTICON','Voice.ico'),('DefaultUIFont','Normal'),('SecureCustomProperties','DESKTOPICON;INSTALLDIR;VOICEAI_OLDER;VOICEAI_NEWER'))
    add('Upgrade',(guid('upgrade'),None,version,None,1,None,'VOICEAI_OLDER'),(guid('upgrade'),version,None,None,2,None,'VOICEAI_NEWER'))
    add('Icon',('Voice.ico',m.Binary('assets/voice_ai.ico')))
    add('TextStyle',('Normal','Segoe UI',9,0,0),('Title','Segoe UI',14,0,1))
    add('Directory',('TARGETDIR',None,'SourceDir'),('ProgramFiles64Folder','TARGETDIR','.'),('INSTALLDIR','ProgramFiles64Folder','VOICEAI|Voice AI'),('DesktopFolder','TARGETDIR','.'),('ProgramMenuFolder','TARGETDIR','.'))
    add('Feature',('Main',None,'Voice AI','Voice AI',1,1,'INSTALLDIR',0))
    add('LaunchCondition',('Installed OR (VersionNT64 AND VersionNT >= 603)','Voice AI requires 64-bit Windows 10 or 11.'),('NOT VOICEAI_NEWER','A newer version of Voice AI is already installed.'))
    add('CustomAction',('Location',51,'ARPINSTALLLOCATION','[INSTALLDIR]'))
    compiler=root/'.cargo-local/bin/rustc.exe'
    env=os.environ.copy()
    if compiler.exists():
        env.update(RUSTUP_HOME=str(root/'.rustup'), CARGO_HOME=str(root/'.cargo-local'))
    else:
        compiler=shutil.which('rustc') or 'rustc'
    cleanup=cache/'cleanup.dll'
    subprocess.run([str(compiler),'--edition=2024','--crate-type=cdylib','-O','installer/cleanup.rs','-o',str(cleanup)],check=True,env=env)
    add('Binary',('VoiceCleanup',m.Binary(str(cleanup))))
    add('RemoveFile',('VoiceDirectory','CMainExe',None,'INSTALLDIR',2))
    add('CustomAction',('PlanCleanup',1,'VoiceCleanup','PlanCleanup'))
    add('InstallExecuteSequence',*[(a,'VOICEAI_OLDER' if a=='RemoveExistingProducts' else c,50 if a=='FindRelatedProducts' else 1510 if a=='RemoveExistingProducts' else i) for a,c,i in sequence.InstallExecuteSequence],('Location','NOT Installed',1050),('PlanCleanup','Installed AND REMOVE~="ALL" AND NOT UPGRADINGPRODUCTCODE',3450))
    add('AdminExecuteSequence',*sequence.AdminExecuteSequence)
    add('AdminUISequence',*[r for r in sequence.AdminUISequence if r[2]>0])
    page=m.Dialog(db,'Welcome',50,50,390,215,3,'Voice AI Setup','Path','Install','Cancel')
    page.text('Heading',18,14,350,26,3,r'{\Title}Install Voice AI')
    page.text('Hint',18,49,350,31,3,'Use a dedicated Voice AI folder. Uninstalling also removes local models, profiles and recordings. WebView2 is required.')
    page.control('Path','PathEdit',18,86,350,19,3,'INSTALLDIR',None,'Desktop',None)
    page.checkbox('Desktop',18,118,344,18,3,'DESKTOPICON','Create a desktop shortcut','Install')
    add('CheckBox',('DESKTOPICON','1'))
    page.line('Line',0,163,390,1)
    b=page.pushbutton('Install',219,177,72,22,3,'Install','Cancel')
    b.event('SetTargetPath','INSTALLDIR',ordering=1)
    b.event('EndDialog','Return',ordering=2)
    page.pushbutton('Cancel',298,177,72,22,3,'Cancel','Path').event('EndDialog','Exit')
    pg=m.Dialog(db,'ProgressDialog',50,50,360,135,1,'Voice AI Setup','Header',None,None)
    pg.text('Header',15,16,320,23,3,r'{\Title}Installing Voice AI')
    pg.control('Bar','ProgressBar',15,66,325,13,65537,None,None,None,None).mapping('SetProgress','Progress')
    for key,title,ev in [('ExitDialog','Voice AI is ready.','Return'),('FatalError','Installation failed.','Exit'),('UserExit','Installation cancelled.','Exit')]:
        w=m.Dialog(db,key,50,50,360,135,3,'Voice AI Setup','Finish','Finish','Finish')
        w.text('Title',16,19,320,26,3,r'{\Title}'+title)
        w.pushbutton('Finish',263,90,74,22,3,'Finish',None).event('EndDialog',ev)
    add('InstallUISequence',*[(a,'NOT REMOVE' if a=='ExitDialog' else c,50 if a=='FindRelatedProducts' else i) for a,c,i in sequence.InstallUISequence],('Welcome','UILevel = 5 AND NOT Installed',1250),('ProgressDialog','UILevel = 5 AND NOT Installed',1260))
    groups={k:cabinet(k) for k in ['base','cuda','hip']}
    groups['app']=[('MainExe',Path(exe.name)),('Flag',Path('installed.flag'))]+[('A%06d'%i,p) for i,p in enumerate(sorted(Path('assets').rglob('*'))) if p.is_file()]
    m.FCICreate(str(cache/'app.cab'),[(str((Path('installer/installed.flag') if k=='Flag' else p).resolve()),k) for k,p in groups['app']])
    dirs={Path('.'):'INSTALLDIR'}
    def directory(p):
        if p not in dirs:
            parent=directory(p.parent)
            key='D%06d'%len(dirs)
            dirs[p]=key
            add('Directory',(key,parent,key+'|'+p.name))
        return dirs[p]
    seq=0
    for i,(name,items) in enumerate(groups.items(),1):
        cab=name+'.cab'
        add('Media',(i,seq+len(items),None,'#'+cab,None,None))
        m.add_stream(db,cab,str(cache/cab))
        for key,path in items:
            seq+=1
            component='C'+key
            add('Component',(component,guid(path.as_posix()),directory(path.parent),256,None,key))
            add('FeatureComponents',('Main',component))
            size=(Path('installer/installed.flag') if key=='Flag' else path).stat().st_size
            add('File',(key,component,key+'|'+path.name,size,None,None,512,seq))
        db.Commit()
    add('Component',('DesktopLink',guid('desktop-link'),'DesktopFolder',260,'DESKTOPICON','DesktopValue'))
    add('FeatureComponents',('Main','DesktopLink'))
    add('Registry',('DesktopValue',2,r'Software\Voice AI Rust','DesktopShortcut','#1','DesktopLink'))
    for key,folder,comp in [('StartLink','ProgramMenuFolder','CMainExe'),('DesktopIcon','DesktopFolder','DesktopLink')]:
        add('Shortcut',(key,folder,'VOICERST|Voice AI Rust',comp,'[#MainExe]',None,'Voice AI Rust',None,'Voice.ico',0,1,'INSTALLDIR'))
    db.Commit()
    print(dest,seq,dest.stat().st_size)

if __name__=='__main__':
    with ProcessPoolExecutor(3) as ex:list(ex.map(create,['base','cuda','hip']))
    build()
