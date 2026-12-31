use std::{
    cell::UnsafeCell,
    ffi::c_void,
    fs::{self, File, OpenOptions},
    io::{self, Write},
    os::windows::fs::MetadataExt,
    path::{Path, PathBuf},
    ptr,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
        mpsc::{self, Receiver, Sender, TryRecvError},
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

type RecResult<T> = Result<T, String>;
const MAX_SECONDS: u64 = 300;
const WAV_MAPPER: u32 = u32::MAX;
const WHDR_DONE: u32 = 0x0000_0001;
const REPARSE_POINT: u32 = 0x400;
const BUFFER_COUNT: usize = 4;
static SERIAL: AtomicU64 = AtomicU64::new(0);

#[repr(C, packed(2))]
struct WaveFormatEx {
    format: u16,
    channels: u16,
    samples_per_second: u32,
    average_bytes_per_second: u32,
    block_align: u16,
    bits_per_sample: u16,
    extra_size: u16,
}
#[repr(C)]
struct WaveHeader {
    data: *mut u8,
    buffer_length: u32,
    bytes_recorded: u32,
    user: usize,
    flags: u32,
    loops: u32,
    next: *mut WaveHeader,
    reserved: usize,
}

#[link(name = "winmm")]
unsafe extern "system" {
    fn waveInGetNumDevs() -> u32;
    fn waveInOpen(
        handle: *mut *mut c_void,
        device_id: u32,
        format: *const WaveFormatEx,
        callback: usize,
        instance: usize,
        flags: u32,
    ) -> u32;
    fn waveInPrepareHeader(handle: *mut c_void, header: *mut WaveHeader, size: u32) -> u32;
    fn waveInUnprepareHeader(handle: *mut c_void, header: *mut WaveHeader, size: u32) -> u32;
    fn waveInAddBuffer(handle: *mut c_void, header: *mut WaveHeader, size: u32) -> u32;
    fn waveInStart(handle: *mut c_void) -> u32;
    fn waveInStop(handle: *mut c_void) -> u32;
    fn waveInReset(handle: *mut c_void) -> u32;
    fn waveInClose(handle: *mut c_void) -> u32;
}

struct Buffer {
    // The driver owns these addresses until WHDR_DONE. UnsafeCell represents
    // driver mutation; no Rust reference reads captured bytes before completion.
    bytes: Box<[UnsafeCell<u8>]>,
    header: Box<UnsafeCell<WaveHeader>>,
    prepared: bool,
}

impl Buffer {
    fn new(size: usize) -> Self {
        let bytes: Box<[_]> = (0..size).map(|_| UnsafeCell::new(0)).collect();
        let header = Box::new(UnsafeCell::new(WaveHeader {
            data: bytes.as_ptr().cast_mut().cast(),
            buffer_length: size as u32,
            bytes_recorded: 0,
            user: 0,
            flags: 0,
            loops: 0,
            next: ptr::null_mut(),
            reserved: 0,
        }));
        Self { bytes, header, prepared: false }
    }

    fn done(&self) -> bool {
        // Read completion only; driver writes while queued.
        unsafe { ptr::read_volatile(ptr::addr_of!((*self.header.get()).flags)) & WHDR_DONE != 0 }
    }

    fn append(&self, out: &mut Vec<u8>, cap: usize) -> RecResult<()> {
        if !self.done() {
            return Err("Microphone buffer incomplete".into());
        }
        let count = unsafe { ptr::read_volatile(ptr::addr_of!((*self.header.get()).bytes_recorded)) } as usize;
        if count > self.bytes.len() || count % 2 != 0 {
            return Err("Invalid microphone buffer".into());
        }
        let count = count.min(cap.saturating_sub(out.len())) & !1;
        if count != 0 {
            // WHDR_DONE indicates the driver relinquished ownership.
            out.extend_from_slice(unsafe { std::slice::from_raw_parts(self.bytes.as_ptr().cast(), count) });
        }
        Ok(())
    }
}

fn mm(code: u32, action: &str) -> RecResult<()> {
    if code == 0 { Ok(()) } else { Err(format!("Microphone {action} failed ({code})")) }
}

struct Device {
    handle: *mut c_void,
    rate: u32,
    buffers: Vec<Buffer>,
}

impl Device {
    fn open() -> RecResult<Self> {
        if unsafe { waveInGetNumDevs() } == 0 {
            return Err("Microphone unavailable".into());
        }
        let mut last = 0;
        for rate in [48_000, 44_100, 24_000, 16_000] {
            let format = WaveFormatEx {
                format: 1, channels: 1, samples_per_second: rate,
                average_bytes_per_second: rate * 2, block_align: 2,
                bits_per_sample: 16, extra_size: 0,
            };
            let mut handle = ptr::null_mut();
            last = unsafe { waveInOpen(&mut handle, WAV_MAPPER, &format, 0, 0, 0) };
            if last != 0 {
                continue;
            }
            let mut dev = Self { handle, rate, buffers: Vec::with_capacity(BUFFER_COUNT) };
            for _ in 0..BUFFER_COUNT {
                dev.buffers.push(Buffer::new((rate / 10 * 2) as usize));
                let b = dev.buffers.last_mut().unwrap();
                mm(unsafe { waveInPrepareHeader(handle, b.header.get(), std::mem::size_of::<WaveHeader>() as u32) }, "prepare")?;
                b.prepared = true;
                mm(unsafe { waveInAddBuffer(handle, b.header.get(), std::mem::size_of::<WaveHeader>() as u32) }, "queue")?;
            }
            mm(unsafe { waveInStart(handle) }, "start")?;
            return Ok(dev);
        }
        Err(format!("Microphone unavailable ({last})"))
    }

    fn capture(&mut self, ctl: Receiver<Command>) -> RecResult<Pcm> {
        let started = Instant::now();
        let cap = self.rate as usize * 2 * MAX_SECONDS as usize;
        let mut bytes = Vec::new();
        let mut next = 0usize;
        loop {
            match ctl.try_recv() {
                Ok(Command::Cancel) | Err(TryRecvError::Disconnected) => return Err("Recording cancelled".into()),
                Ok(Command::Stop) => break,
                Err(TryRecvError::Empty) => {}
            }
            if started.elapsed() >= Duration::from_secs(MAX_SECONDS) || bytes.len() >= cap {
                break;
            }
            if self.buffers[next].done() {
                let b = &self.buffers[next];
                b.append(&mut bytes, cap)?;
                // A completed buffer is ours again until it is requeued.
                unsafe { ptr::write_volatile(ptr::addr_of_mut!((*b.header.get()).bytes_recorded), 0); }
                mm(unsafe { waveInAddBuffer(self.handle, b.header.get(), std::mem::size_of::<WaveHeader>() as u32) }, "queue")?;
                next = (next + 1) % self.buffers.len();
            } else {
                thread::sleep(Duration::from_millis(10));
            }
        }
        // Stop finishes the partial current buffer. Reset returns all queued
        // buffers; copy the outstanding bytes exactly once in FIFO ring order.
        mm(unsafe { waveInStop(self.handle) }, "stop")?;
        mm(unsafe { waveInReset(self.handle) }, "reset")?;
        for i in 0..self.buffers.len() {
            let b = &self.buffers[(next + i) % self.buffers.len()];
            b.append(&mut bytes, cap)?;
        }
        if bytes.is_empty() {
            return Err("Empty microphone recording".into());
        }
        Ok(Pcm { rate: self.rate, bytes })
    }
}

impl Drop for Device {
    fn drop(&mut self) {
        if self.handle.is_null() { return; }
        let _ = unsafe { waveInReset(self.handle) };
        let mut safe_to_free = true;
        for b in &mut self.buffers {
            if b.prepared {
                let status = unsafe { waveInUnprepareHeader(self.handle, b.header.get(), std::mem::size_of::<WaveHeader>() as u32) };
                if status != 0 { safe_to_free = false; }
            }
        }
        let closed = unsafe { waveInClose(self.handle) } == 0;
        // If a defective driver refuses to release a buffer, prefer a bounded
        // process-lifetime leak over giving it a dangling pointer.
        if !safe_to_free && !closed {
            for b in self.buffers.drain(..) { std::mem::forget(b); }
        }
    }
}

#[derive(Clone, Copy)]
enum Command { Stop, Cancel }
struct Pcm { rate: u32, bytes: Vec<u8> }
struct Active {
    attempt: u64,
    control: Sender<Command>,
    worker: JoinHandle<RecResult<Pcm>>,
}
impl Active {
    fn wait_finished(&self, timeout: Duration) -> bool {
        let until = Instant::now() + timeout;
        while !self.worker.is_finished() && Instant::now() < until {
            thread::sleep(Duration::from_millis(10));
        }
        self.worker.is_finished()
    }
    fn abort(self) {
        let _ = self.control.send(Command::Cancel);
        if self.wait_finished(Duration::from_secs(2)) { let _ = self.worker.join(); }
        // A stuck driver cannot block the application forever. Detached worker
        // holds only PCM in memory, never a file, and cancellation stays queued.
    }
    fn finish(self) -> RecResult<Pcm> {
        let _ = self.control.send(Command::Stop);
        if !self.wait_finished(Duration::from_secs(5)) {
            let _ = self.control.send(Command::Cancel);
            return Err("Microphone stop timed out".into());
        }
        self.worker.join().map_err(|_| "Microphone worker failed".to_string())?
    }
}
pub struct Sample {
    pub attempt: u64,
    path: PathBuf,
}
impl Sample {
    pub fn path(&self) -> &Path { &self.path }
}
impl Drop for Sample {
    fn drop(&mut self) {
        // Only delete the regular file exclusively created by this instance.
        if self.path.parent().is_some_and(safe_dir) && regular_file(&self.path) { let _ = fs::remove_file(&self.path); }
    }
}

fn regular_file(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_file() && m.file_attributes() & REPARSE_POINT == 0)
}

fn safe_dir(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_dir() && m.file_attributes() & REPARSE_POINT == 0)
}

fn checked_dir(path: &Path) -> io::Result<()> {
    match fs::create_dir(path) {
        Ok(()) => (),
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
        Err(e) => return Err(e),
    }
    if !safe_dir(path) {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "Invalid recording cache directory"));
    }
    Ok(())
}

fn is_recording_filename(name: &str) -> bool {
    let Some(stem) = name.strip_prefix("recording-").and_then(|s| s.strip_suffix(".wav")) else { return false; };
    let fields: Vec<_> = stem.split('-').collect();
    fields.len() == 3 && fields.iter().all(|f| !f.is_empty() && f.bytes().all(|b| b.is_ascii_digit()))
}

fn write_wav(mut file: File, pcm: &Pcm) -> io::Result<()> {
    let n = u32::try_from(pcm.bytes.len()).map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "Recording too large"))?;
    if n == 0 || n % 2 != 0 || ![48_000,44_100,24_000,16_000].contains(&pcm.rate) || n as u64 > pcm.rate as u64 * 2 * MAX_SECONDS {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "Invalid recording data"));
    }
    file.write_all(b"RIFF")?;
    file.write_all(&(36 + n).to_le_bytes())?;
    file.write_all(b"WAVEfmt ")?;
    file.write_all(&16u32.to_le_bytes())?;
    file.write_all(&1u16.to_le_bytes())?;
    file.write_all(&1u16.to_le_bytes())?;
    file.write_all(&pcm.rate.to_le_bytes())?;
    file.write_all(&(pcm.rate * 2).to_le_bytes())?;
    file.write_all(&2u16.to_le_bytes())?;
    file.write_all(&16u16.to_le_bytes())?;
    file.write_all(b"data")?;
    file.write_all(&n.to_le_bytes())?;
    file.write_all(&pcm.bytes)?;
    file.sync_all()
}

fn store_sample(cache: &Path, attempt: u64, pcm: &Pcm) -> RecResult<Arc<Sample>> {
    checked_dir(cache).map_err(|_| "Cannot create recording cache".to_string())?;
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos();
    let serial = SERIAL.fetch_add(1, Ordering::Relaxed);
    let path = cache.join(format!("recording-{}-{stamp}-{serial}.wav", std::process::id()));
    let file = OpenOptions::new().create_new(true).write(true).open(&path)
        .map_err(|_| "Cannot create temporary recording".to_string())?;
    if write_wav(file, pcm).is_err() {
        let _ = fs::remove_file(&path);
        return Err("Cannot save temporary recording".into());
    }
    Ok(Arc::new(Sample { attempt, path }))
}

pub struct Controller {
    cache: PathBuf,
    form: u64,
    closed: bool,
    cancelled_through: u64,
    active: Option<Active>,
    sample: Option<Arc<Sample>>,
}
impl Controller {
    pub fn new(cache: PathBuf) -> Self {
        // Called after acquiring the application's single-instance guard.
        // Only remove abandoned WAVs with the application's private filename
        // grammar from its own non-reparse-point cache directory.
        if checked_dir(&cache).is_ok() {
            if let Ok(items) = fs::read_dir(&cache) {
                for item in items.flatten() {
                    let path = item.path();
                    if item.file_name().to_str().is_some_and(is_recording_filename) && regular_file(&path) {
                        let _ = fs::remove_file(path);
                    }
                }
            }
        }
        Self { cache, form: 0, closed: true, cancelled_through: 0, active: None, sample: None }
    }

    fn advance(&mut self, form: u64) -> bool {
        if form == 0 || form < self.form { return false; }
        if form > self.form {
            self.close_all();
            self.form = form;
            self.closed = false;
            self.cancelled_through = 0;
        }
        !self.closed
    }

    pub fn start(&mut self, form: u64, attempt: u64) -> RecResult<()> {
        if !self.advance(form) || attempt == 0 || attempt <= self.cancelled_through || self.active.is_some() {
            return Err("Expired recording request".into());
        }
        checked_dir(&self.cache).map_err(|_| "Cannot create recording cache".to_string())?;
        let (ready_tx, ready_rx) = mpsc::sync_channel(1);
        let (ctl_tx, ctl_rx) = mpsc::channel();
        let worker = thread::spawn(move || {
            let mut dev = match Device::open() {
                Ok(dev) => dev,
                Err(e) => {
                    let _ = ready_tx.send(Err(e.clone()));
                    return Err(e);
                }
            };
            if ready_tx.send(Ok(())).is_err() { return Err("Recording cancelled".into()); }
            dev.capture(ctl_rx)
        });
        let active = Active { attempt, control: ctl_tx, worker };
        match ready_rx.recv_timeout(Duration::from_secs(6)) {
            Ok(Ok(())) => { self.active = Some(active); Ok(()) },
            Ok(Err(e)) => { active.abort(); Err(e) },
            Err(_) => {
                // Driver initialization may be blocked; do not wait indefinitely.
                let _ = active.control.send(Command::Cancel);
                drop(active.worker);
                Err("Microphone startup timed out".into())
            },
        }
    }

    pub fn stop(&mut self, form: u64, attempt: u64) -> RecResult<Arc<Sample>> {
        if form != self.form || self.closed || !self.active.as_ref().is_some_and(|a| a.attempt == attempt) {
            return Err("Expired recording request".into());
        }
        let active = self.active.take().unwrap();
        let pcm = active.finish()?;
        let sample = store_sample(&self.cache, attempt, &pcm)?;
        self.sample = Some(sample.clone());
        self.cancelled_through = self.cancelled_through.max(attempt);
        Ok(sample)
    }

    pub fn cancel(&mut self, form: u64, attempt: u64) {
        if !self.advance(form) { return; }
        self.cancelled_through = self.cancelled_through.max(attempt);
        if self.active.as_ref().is_some_and(|a| a.attempt == attempt) {
            self.active.take().unwrap().abort();
        }
        // Keep a previous successfully selected recording intact.
    }

    pub fn close(&mut self, form: u64) {
        if form == 0 || form < self.form { return; }
        if form > self.form { self.form = form; }
        self.close_all();
    }

    pub fn close_all(&mut self) {
        self.closed = true;
        if let Some(active) = self.active.take() { active.abort(); }
        self.sample = None;
    }

    pub fn sample(&self, form: u64, attempt: u64) -> RecResult<Arc<Sample>> {
        if form != self.form || self.closed {
            return Err("Expired recording request".into());
        }
        self.sample.as_ref().filter(|s| s.attempt == attempt && regular_file(s.path())).cloned()
            .ok_or_else(|| "Recording not available".to_string())
    }

    pub fn busy(&self) -> bool { self.active.is_some() }
}
impl Drop for Controller {
    fn drop(&mut self) { self.close_all(); }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn cache() -> PathBuf {
        std::env::temp_dir().join(format!("voice-ai-mic-test-{}-{}", std::process::id(), SERIAL.fetch_add(1, Ordering::Relaxed)))
    }
    fn pcm() -> Pcm { Pcm { rate: 24_000, bytes: vec![1,2,3,4,5,6,7,8] } }

    #[test]
    fn synthetic_pcm_wav_and_raii_cleanup() {
        let dir = cache();
        let s = store_sample(&dir, 1, &pcm()).unwrap();
        let b = fs::read(s.path()).unwrap();
        assert_eq!(&b[0..4], b"RIFF");
        assert_eq!(&b[8..12], b"WAVE");
        assert_eq!(&b[24..28], &24_000u32.to_le_bytes());
        assert_eq!(&b[40..44], &8u32.to_le_bytes());
        assert_eq!(&b[44..], &pcm().bytes);
        let path = s.path().to_owned();
        let held = s.clone();
        drop(s);
        assert!(path.exists());
        drop(held);
        assert!(!path.exists());
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn synthetic_stop_cancel_and_stale_start() {
        fn fake_active(attempt: u64) -> Active {
            let (control, rx) = mpsc::channel();
            let worker = thread::spawn(move || match rx.recv() {
                Ok(Command::Stop) => Ok(pcm()),
                _ => Err("Recording cancelled".into()),
            });
            Active { attempt, control, worker }
        }
        let dir = cache();
        let mut c = Controller::new(dir.clone());
        assert!(c.advance(10));
        c.active = Some(fake_active(1));
        assert!(c.busy());
        let s = c.stop(10,1).unwrap();
        let original = s.path().to_owned();
        drop(s);
        assert!(!c.busy() && original.exists());
        c.active = Some(fake_active(2));
        c.cancel(10,2);
        assert!(!c.busy());
        assert!(c.start(10,2).is_err()); // rejected before touching hardware
        assert_eq!(c.sample(10,1).unwrap().path(), original);
        c.active = Some(fake_active(3));
        let s2 = c.stop(10,3).unwrap();
        assert!(!original.exists()); // old successful sample retired
        let path2 = s2.path().to_owned();
        c.close(10);
        assert!(path2.exists()); // active preview/import may hold Arc
        drop(s2);
        assert!(!path2.exists());
        assert!(c.start(10,4).is_err()); // closed request never starts hardware
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn startup_cleanup_only_own_recordings_and_cancel_preserves_previous() {
        let dir = cache();
        fs::create_dir(&dir).unwrap();
        let stale = dir.join("recording-123-456-789.wav");
        let personal = dir.join("untouched.wav");
        fs::write(&stale, b"old").unwrap();
        fs::write(&personal, b"keep").unwrap();
        let mut c = Controller::new(dir.clone());
        assert!(!stale.exists() && personal.exists());
        assert!(c.advance(1));
        let s = store_sample(&dir, 1, &pcm()).unwrap();
        let path = s.path().to_owned();
        c.sample = Some(s);
        c.cancel(1, 2);
        assert_eq!(c.sample(1, 1).unwrap().path(), path);
        assert!(!c.busy());
        assert!(c.cancelled_through >= 2);
        c.close(1);
        assert!(!path.exists());
        assert!(!c.advance(1));
        assert!(c.sample(1, 1).is_err());
        assert!(c.advance(2));
        c.close(1); // stale earlier form must not close the current one.
        assert!(c.advance(2));
        c.close_all();
        fs::remove_file(personal).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
