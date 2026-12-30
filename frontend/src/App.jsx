import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity, ArrowRight, ArrowUpRight, Bell, Camera,
  Check, ChevronDown, CircleHelp, Clock3, LayoutDashboard, MapPin,
  LogOut, MoreHorizontal, Plus, Search, Settings2, ShieldAlert, ShieldCheck, ScanLine,
  Users, Wifi, WifiOff, X,
} from 'lucide-react';

const navigation = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'cameras', label: 'Cameras', icon: Camera },
  { id: 'demo', label: 'Live demo', icon: Wifi },
  { id: 'scans', label: 'Scan history', icon: ScanLine },
  { id: 'customers', label: 'Customers', icon: Users },
  { id: 'alerts', label: 'Alerts', icon: Bell },
];

const modeLabels = {
  intrusion: 'Intrusion detection', people_count: 'People counting',
  vehicle_count: 'Vehicle counting', animal: 'Animal detection', health: 'Camera health',
  barcode_scan: 'Barcode scanning', warehouse: 'Warehouse boxes and barcodes',
};

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  if (!response.ok) {
    let body = {};
    try { body = await response.json(); } catch { /* Empty response. */ }
    const requestError = new Error(body.detail || `Request failed (${response.status})`);
    requestError.status = response.status;
    throw requestError;
  }
  if (response.status === 204) return null;
  return response.json();
}

function formatTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}

function formatFileSize(bytes = 0) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function initials(name = 'VisionPulse') {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase()).join('');
}

function App() {
  const [page, setPage] = useState('overview');
  const [authLoading, setAuthLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [username, setUsername] = useState('');
  const [authError, setAuthError] = useState('');
  const [loginBusy, setLoginBusy] = useState(false);
  const [summary, setSummary] = useState(null);
  const [cameras, setCameras] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [events, setEvents] = useState([]);
  const [barcodeEvents, setBarcodeEvents] = useState([]);
  const [modal, setModal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [search, setSearch] = useState('');

  const refresh = useCallback(async () => {
    try {
      const [nextSummary, nextCameras, nextCustomers, nextEvents] = await Promise.all([
        api('/api/summary'), api('/api/cameras'), api('/api/customers'), api('/api/events?limit=200'),
      ]);
      let nextBarcodeEvents;
      try {
        nextBarcodeEvents = await api('/api/barcodes?limit=500');
      } catch {
        // Keep scan history available while an older deployment lacks the dedicated endpoint.
        nextBarcodeEvents = nextEvents.filter((event) => event.kind === 'barcode');
      }
      setSummary(nextSummary);
      setCameras(nextCameras);
      setCustomers(nextCustomers);
      setEvents(nextEvents);
      setBarcodeEvents(nextBarcodeEvents);
      setError('');
    } catch (requestError) {
      setError(requestError.message || 'Could not connect to VisionPulse.');
      if (requestError.status === 401) setAuthenticated(false);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api('/api/auth/me')
      .then((session) => {
        if (!active) return;
        setAuthenticated(true);
        setUsername(session.username || 'Administrator');
      })
      .catch((requestError) => {
        if (!active) return;
        setAuthenticated(false);
        if (requestError.status !== 401) setAuthError(requestError.message);
      })
      .finally(() => { if (active) setAuthLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (authLoading || !authenticated) return undefined;
    refresh();
    const timer = window.setInterval(refresh, 15000);
    return () => window.clearInterval(timer);
  }, [authLoading, authenticated, refresh]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = window.setTimeout(() => setNotice(''), 3200);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const filteredCameras = useMemo(() => {
    const query = search.toLowerCase().trim();
    if (!query) return cameras;
    return cameras.filter((camera) => [camera.name, camera.customer_name, camera.location, camera.ai_mode]
      .some((value) => String(value || '').toLowerCase().includes(query)));
  }, [cameras, search]);

  const filteredCustomers = useMemo(() => {
    const query = search.toLowerCase().trim();
    if (!query) return customers;
    return customers.filter((customer) => [customer.name, customer.business, customer.phone, customer.sector]
      .some((value) => String(value || '').toLowerCase().includes(query)));
  }, [customers, search]);

  async function handleCreate(kind, values) {
    await api(`/api/${kind}`, { method: 'POST', body: JSON.stringify(values) });
    setModal(null);
    setNotice(kind === 'customers' ? 'Customer added to your network.' : 'Camera added to your network.');
    await refresh();
  }

  async function handleDelete(kind, item) {
    const label = kind === 'cameras' ? 'camera' : 'customer';
    if (!window.confirm(`Remove ${label} “${item.name}”?`)) return;
    try {
      await api(`/api/${kind}/${item.id}`, { method: 'DELETE' });
      setNotice(`${label[0].toUpperCase()}${label.slice(1)} removed.`);
      await refresh();
    } catch (requestError) {
      setNotice(requestError.message);
    }
  }

  async function handleLogin(credentials) {
    setLoginBusy(true);
    setAuthError('');
    try {
      const session = await api('/api/auth/login', { method: 'POST', body: JSON.stringify(credentials) });
      setUsername(session.username || credentials.username);
      setAuthenticated(true);
      setError('');
    } catch (requestError) {
      setAuthError(requestError.message);
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleLogout() {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* Clear the client view even if the request fails. */ }
    setAuthenticated(false);
    setUsername('');
    setSummary(null);
    setCameras([]);
    setCustomers([]);
    setEvents([]);
    setBarcodeEvents([]);
  }

  const pageTitle = navigation.find((item) => item.id === page)?.label || 'Overview';
  if (authLoading) return <div className="auth-loading">Loading VisionPulse…</div>;
  if (!authenticated) return <LoginPage error={authError} busy={loginBusy} onLogin={handleLogin} />;
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview" onClick={() => setPage('overview')} aria-label="VisionPulse home">
          <span className="brand-mark"><Activity size={19} strokeWidth={2.5} /></span>
          <span className="brand-word">vision<span>pulse</span></span>
        </a>
        <div className="workspace-switcher">
          <div className="workspace-avatar">VP</div>
          <div className="workspace-copy"><strong>My workspace</strong><span>Dealer account</span></div>
          <ChevronDown size={15} />
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navigation.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`nav-item ${page === id ? 'selected' : ''}`} onClick={() => { setPage(id); setSearch(''); }}>
              <Icon size={17} strokeWidth={1.8} /><span>{label}</span>
              {id === 'alerts' && summary?.alerts_today > 0 && <span className="nav-count">{summary.alerts_today}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-help"><div className="help-icon"><CircleHelp size={17} /></div><div><strong>Need a hand?</strong><span>Visit the help center</span></div><ArrowRight size={14} /></div>
        <div className="profile-row"><div className="profile-avatar">{initials(username || 'Admin')}</div><div className="profile-copy"><strong>{username || 'Administrator'}</strong><span>Signed in</span></div><button className="profile-logout" onClick={handleLogout} aria-label="Sign out" title="Sign out"><LogOut size={16} /></button></div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb"><span>Workspace</span><span className="crumb-slash">/</span><strong>{pageTitle}</strong></div>
          <div className="topbar-actions">
            {summary?.demo_mode && <span className="demo-environment"><i /> DEMO DATA</span>}
            <label className="global-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search cameras, customers..." aria-label="Search" /><kbd>⌘ K</kbd></label>
            <button className="icon-button notification-button" aria-label="Notifications" onClick={() => setPage('alerts')}><Bell size={17} />{(summary?.alerts_today || 0) > 0 && <i />}</button>
            <div className="top-avatar">VP</div>
          </div>
        </header>

        <div className="content-wrap">
          {error && <div className="error-banner"><WifiOff size={16} /><span>{error} Make sure the VisionPulse API is running.</span><button onClick={refresh}>Retry</button></div>}
          {page === 'overview' && <Overview summary={summary} cameras={cameras} events={events} loading={loading} setPage={setPage} openModal={setModal} />}
          {page === 'cameras' && <CamerasPage cameras={filteredCameras} loading={loading} openModal={setModal} onDelete={(camera) => handleDelete('cameras', camera)} />}
          {page === 'demo' && <DemoPage cameras={cameras} barcodeEvents={barcodeEvents} setPage={setPage} />}
          {page === 'scans' && <BarcodeHistoryPage events={barcodeEvents} />}
          {page === 'customers' && <CustomersPage customers={filteredCustomers} loading={loading} openModal={setModal} onDelete={(customer) => handleDelete('customers', customer)} />}
          {page === 'alerts' && <AlertsPage events={events} loading={loading} />}
        </div>
      </main>

      {modal && <RecordModal type={modal} customers={customers} onClose={() => setModal(null)} onSave={handleCreate} />}
      {notice && <div className="toast"><Check size={16} />{notice}</div>}
    </div>
  );
}

function PageHeading({ eyebrow, title, description, action }) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>;
}

function Overview({ summary, cameras, events, loading, setPage, openModal }) {
  const cards = [
    { label: 'Total customers', value: summary?.customers ?? '—', note: 'Businesses connected', icon: Users, tone: 'violet', change: 'Your network' },
    { label: 'Managed cameras', value: summary?.cameras ?? '—', note: `${summary?.online ?? 0} currently online`, icon: Camera, tone: 'blue', change: 'Across your accounts' },
    { label: 'System health', value: summary?.cameras ? `${Math.round((summary.online / summary.cameras) * 100)}%` : '—', note: `${summary?.offline ?? 0} cameras need attention`, icon: ShieldCheck, tone: 'green', change: 'Online availability' },
    { label: 'Alerts today', value: summary?.alerts_today ?? '—', note: 'Events received today', icon: ShieldAlert, tone: 'amber', change: 'Live monitoring' },
  ];
  return <>
    <PageHeading eyebrow={`${new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date()).toUpperCase()} · YOUR NETWORK AT A GLANCE`} title={new Date().getHours() < 12 ? 'Good morning' : new Date().getHours() < 18 ? 'Good afternoon' : 'Good evening'} description="Here’s what’s happening across your camera network." action={<button className="button button-primary" onClick={() => openModal('camera')}><Plus size={16} /> Add a camera</button>} />
    <div className="metric-grid">{cards.map(({ label, value, note, icon: Icon, tone, change }) => <article className="metric-card" key={label}><div className="metric-top"><span>{label}</span><span className={`metric-icon ${tone}`}><Icon size={17} /></span></div><div className="metric-value">{loading ? <span className="skeleton" /> : value}</div><div className="metric-bottom"><span className="metric-note">{note}</span><span className="metric-change"><ArrowUpRight size={13} /> {change}</span></div></article>)}</div>
    <div className="overview-grid">
      <section className="surface camera-overview"><div className="section-heading"><div><h2>Camera network</h2><p>Live status from your connected devices</p></div><button className="text-button" onClick={() => setPage('cameras')}>View all <ArrowRight size={14} /></button></div>
        {cameras.length ? <div className="camera-list">{cameras.slice(0, 5).map((camera) => <CameraRow key={camera.id} camera={camera} compact />)}</div> : <EmptyState icon={Camera} title="Your network is ready" text="Add a camera to start monitoring its health and activity." action={<button className="button button-primary button-small" onClick={() => openModal('camera')}><Plus size={14} /> Add camera</button>} />}
      </section>
      <section className="surface alert-overview"><div className="section-heading"><div><h2>Recent activity</h2><p>Latest alerts from your cameras</p></div><button className="text-button" onClick={() => setPage('alerts')}>All alerts <ArrowRight size={14} /></button></div>
        {events.length ? <div className="activity-list">{events.slice(0, 5).map((event) => <ActivityRow key={event.id} event={event} />)}</div> : <EmptyState icon={Bell} title="All quiet for now" text="New camera alerts will show up here." />}
      </section>
    </div>
    <div className="bottom-grid">
      <section className="surface status-surface"><div className="section-heading"><div><h2>Network status</h2><p>Camera connection overview</p></div><span className="live-tag"><i /> LIVE</span></div><NetworkStatus summary={summary} /></section>
      <section className="surface getting-started"><div className="getting-icon"><Wifi size={19} /></div><div><div className="eyebrow">NEXT STEP</div><h2>Bring your cameras online</h2><p>Register cameras, assign AI modes, and connect them to the VisionPulse monitor.</p><button className="text-button" onClick={() => setPage('cameras')}>Manage cameras <ArrowRight size={14} /></button></div></section>
    </div>
  </>;
}

function NetworkStatus({ summary }) {
  const total = summary?.cameras || 0;
  const online = summary?.online || 0;
  const percent = total ? Math.round(online / total * 100) : 0;
  return <div className="network-content"><div className="donut-wrap"><div className="donut" style={{ '--progress': `${percent}%` }}><div className="donut-center"><strong>{total ? `${percent}%` : '—'}</strong><span>online</span></div></div></div><div className="status-legend"><div><span className="legend-dot online-dot" /><span>Online</span><strong>{online}</strong></div><div><span className="legend-dot offline-dot" /><span>Offline</span><strong>{summary?.offline || 0}</strong></div><div><span className="legend-dot all-dot" /><span>Total cameras</span><strong>{total}</strong></div></div></div>;
}

function CameraRow({ camera, compact = false, onDelete }) {
  const online = camera.status === 'online';
  return <div className={`camera-row ${compact ? 'compact' : ''}`}><div className="camera-identity"><div className={`camera-thumb ${online ? 'thumb-online' : ''}`}><Camera size={18} /></div><div className="camera-main"><strong>{camera.name}</strong><span><MapPin size={12} />{camera.location || camera.customer_name || 'Location not set'}</span></div></div><span className="camera-customer">{camera.customer_name || 'Unassigned'}</span><span className="camera-mode">{modeLabels[camera.ai_mode] || camera.ai_mode}</span><span className={`status-pill ${online ? 'is-online' : 'is-offline'}`}><i />{camera.status}</span>{!compact && <><span className="last-seen"><Clock3 size={12} /> {formatTime(camera.last_seen)}</span><button className="icon-button subtle" aria-label={`Remove ${camera.name}`} onClick={() => onDelete(camera)}><MoreHorizontal size={17} /></button></>}</div>;
}

function ActivityRow({ event }) {
  const critical = event.severity === 'critical';
  const barcodeMatch = event.kind === 'barcode' ? event.message.match(/^Barcode scanned \(([^)]+)\):\s*([\s\S]*)$/) : null;
  return <div className={`activity-row ${barcodeMatch ? 'barcode-event-row' : ''}`}><div className={`activity-icon ${critical ? 'critical' : 'warning'}`}>{critical ? <ShieldAlert size={15} /> : <Activity size={15} />}</div><div className="activity-copy">{barcodeMatch ? <><strong>{barcodeMatch[1]} detected</strong><code className="barcode-value">{barcodeMatch[2]}</code></> : <strong>{event.message}</strong>}<span>{event.camera_name || 'System'} · {formatTime(event.created_at)}</span></div><ArrowRight className="activity-arrow" size={14} /></div>;
}

function EmptyState({ icon: Icon, title, text, action }) {
  return <div className="empty-state"><div className="empty-icon"><Icon size={19} /></div><strong>{title}</strong><p>{text}</p>{action}</div>;
}

function DemoPage({ cameras, barcodeEvents, setPage }) {
  const [cameraId, setCameraId] = useState('');
  const [aiMode, setAiMode] = useState('warehouse');
  const [file, setFile] = useState(null);
  const [referenceCm, setReferenceCm] = useState('');
  const [referencePx, setReferencePx] = useState('');
  const [previewUrl, setPreviewUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [error, setError] = useState('');

  async function uploadVideo(event) {
    event.preventDefault();
    if (!file) {
      setError('Choose a warehouse MP4, MOV, AVI, or MKV video.');
      return;
    }
    setBusy(true);
    setError('');
    setUploadProgress(0);
    const form = new FormData();
    form.append('file', file);
    if (cameraId) form.append('camera_id', cameraId);
    form.append('ai_mode', aiMode);
    if (referenceCm && referencePx) {
      form.append('reference_cm', referenceCm);
      form.append('reference_px', referencePx);
    }
    try {
      const body = await new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open('POST', '/api/demos/upload');
        request.upload.onprogress = (progressEvent) => {
          if (progressEvent.lengthComputable) setUploadProgress(Math.round(progressEvent.loaded / progressEvent.total * 100));
        };
        request.onload = () => {
          let result = {};
          try { result = JSON.parse(request.responseText); } catch { /* Report the HTTP status below. */ }
          if (request.status >= 200 && request.status < 300) resolve(result);
          else reject(new Error(result.detail || `Upload failed (${request.status}).`));
        };
        request.onerror = () => reject(new Error('Upload connection failed. Check the connection and try again.'));
        request.onabort = () => reject(new Error('Upload was cancelled.'));
        request.send(form);
      });
      setPreviewUrl(body.stream_url);
    } catch (uploadError) {
      setError(uploadError.message);
    } finally {
      setBusy(false);
    }
  }

  function openCamera() {
    setError('');
    if (!cameraId) {
      setError('Select a registered camera.');
      return;
    }
    const params = new URLSearchParams({ ai_mode: aiMode });
    if (referenceCm && referencePx) {
      params.set('reference_cm', referenceCm);
      params.set('reference_px', referencePx);
    }
    setPreviewUrl(`/api/cameras/${cameraId}/stream?${params}`);
  }

  return <>
    <PageHeading eyebrow="CLIENT DEMONSTRATION" title="Live warehouse demo" description="Test a supplied video or connect a registered RTSP CCTV camera." />
    <div className="demo-grid">
      <section className="surface demo-controls">
        <h2>Detection source</h2>
        <div className="form-field"><span>Camera</span><select value={cameraId} onChange={(event) => setCameraId(event.target.value)}><option value="">Demo without registration</option>{cameras.map((camera) => <option key={camera.id} value={camera.id}>{camera.name}</option>)}</select></div>
        <div className="form-field"><span>AI mode</span><select value={aiMode} onChange={(event) => setAiMode(event.target.value)}><option value="warehouse">Warehouse boxes and barcodes</option><option value="barcode_scan">Barcode scanning</option><option value="people_count">People counting</option><option value="intrusion">Camera health and people</option></select></div>
        {aiMode === 'warehouse' && <><div className="form-grid"><Field label="Known reference length (cm)" type="number" min="0.1" step="0.1" value={referenceCm} onChange={(event) => setReferenceCm(event.target.value)} placeholder="e.g. 10" /><Field label="Same reference in video (pixels)" type="number" min="1" step="1" value={referencePx} onChange={(event) => setReferencePx(event.target.value)} placeholder="e.g. 120" /></div><p className="demo-note">Place a ruler or known-size object beside the carton at the same distance. Measure its pixel length in the video. The detected carton length will then be converted to cm.</p></>}
        <div className="form-field"><span>Provided warehouse video</span><input type="file" accept=".mp4,.mov,.avi,.mkv,video/*" onChange={(event) => setFile(event.target.files?.[0] || null)} />{file && <span className="selected-file-size">Selected: {file.name} · {formatFileSize(file.size)}</span>}</div>
        {file && file.size > 100 * 1024 * 1024 && <p className="upload-tip">This is a large file. A short 10–30 second 1080p clip with clearly visible labels will upload faster and is usually enough for a demo.</p>}
        <button className="button button-primary" onClick={uploadVideo} disabled={busy}>{busy ? uploadProgress < 100 ? `Uploading ${uploadProgress}%…` : 'Preparing video…' : 'Upload and analyze video'}</button>
        {busy && <div className="upload-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={uploadProgress}><div style={{ width: `${uploadProgress}%` }} /></div>}
        <div className="demo-divider"><span>OR</span></div>
        <button className="button button-secondary" onClick={openCamera}>Open registered RTSP camera</button>
        {error && <div className="form-error">{error}</div>}
        <p className="demo-note">Carton detection needs a trained model. Configure VISIONPULSE_BOX_MODEL for local weights or ROBOFLOW_API_KEY for the optional hosted model. Hosted inference sends video frames to Roboflow and may use credits. Barcode scanning works without either.</p>
      </section>
      <section className="surface demo-preview">
        <div className="section-heading"><div><h2>Live detection preview</h2><p>The server processes the selected source and streams annotated frames.</p></div>{previewUrl && <span className="live-tag"><i /> LIVE</span>}</div>
        {previewUrl ? <img className="demo-image" src={previewUrl} alt="Annotated live warehouse detection preview" /> : <div className="demo-placeholder"><Camera size={34} /><strong>No source selected</strong><span>Upload a video or open an RTSP camera.</span></div>}
      </section>
    </div>
    <div className="last-scan-summary"><div><span>Latest scan time</span><strong>{barcodeEvents.length ? formatTime(barcodeEvents[0].created_at) : 'No scans yet'}</strong></div><button className="button button-secondary button-small" onClick={() => setPage('scans')}>View saved scan details <ArrowRight size={14} /></button></div>
  </>;
}

function BarcodeHistoryPage({ events }) {
  function details(message = '') {
    const match = message.match(/^Barcode scanned \(([^)]+)\):\s*([\s\S]*)$/);
    return match ? { format: match[1], value: match[2] } : { format: 'Barcode / QR', value: message };
  }
  return <><PageHeading eyebrow="DETECTION RECORDS" title="Scan history" description="Full QR and barcode values saved by VisionPulse." /><section className="surface data-surface barcode-history">
    <div className="table-toolbar"><div><h2>Saved scans <span className="count-chip">{events.length}</span></h2><p>Newest scans appear first. This list refreshes automatically.</p></div><span className="live-tag"><i /> AUTO REFRESH</span></div>
    <div className="barcode-table-head"><span>CODE TYPE</span><span>FULL SCANNED VALUE</span><span>SCANNED AT</span></div>
    {events.map((event) => {
      const code = details(event.message);
      return <div className="barcode-table-row" key={event.id}>
        <span><span className="code-format-pill">{code.format}</span></span>
        <code className="barcode-table-value">{code.value}</code>
        <span>{formatTime(event.created_at)}</span>
      </div>;
    })}
    {!events.length && <div className="barcode-history-empty">No scans saved yet. Start a barcode scan to build the history.</div>}
  </section></>;
}

function CamerasPage({ cameras, loading, openModal, onDelete }) {
  return <><PageHeading eyebrow="DEVICE MANAGEMENT" title="Cameras" description="Manage camera connections and AI monitoring modes." action={<button className="button button-primary" onClick={() => openModal('camera')}><Plus size={16} /> Add a camera</button>} /><section className="surface data-surface"><div className="table-toolbar"><div><h2>All cameras <span className="count-chip">{cameras.length}</span></h2><p>Camera health refreshes automatically</p></div><div className="table-filter"><Settings2 size={15} /> All statuses <ChevronDown size={14} /></div></div><div className="camera-table-head"><span>CAMERA</span><span>CUSTOMER</span><span>AI MODE</span><span>STATUS</span><span>LAST SEEN</span><span /></div>{cameras.map((camera) => <CameraRow key={camera.id} camera={camera} onDelete={onDelete} />)}{!cameras.length && <EmptyState icon={Camera} title={loading ? 'Loading cameras…' : 'No cameras registered'} text={loading ? 'Fetching your camera network.' : 'Add a camera to start managing its status and AI mode.'} action={!loading && <button className="button button-primary button-small" onClick={() => openModal('camera')}><Plus size={14} /> Add camera</button>} />}</section></>;
}

function CustomersPage({ customers, loading, openModal, onDelete }) {
  return <><PageHeading eyebrow="CUSTOMER MANAGEMENT" title="Customers" description="Keep your CCTV customers and their camera networks organized." action={<button className="button button-primary" onClick={() => openModal('customer')}><Plus size={16} /> Add a customer</button>} /><section className="surface data-surface"><div className="table-toolbar"><div><h2>Customer directory <span className="count-chip">{customers.length}</span></h2><p>Customer accounts managed by your dealership</p></div><button className="button button-secondary button-small" onClick={() => openModal('customer')}><Plus size={14} /> New customer</button></div><div className="customer-table-head"><span>CUSTOMER</span><span>BUSINESS</span><span>SECTOR</span><span>PHONE</span><span>CAMERAS</span><span /></div>{customers.map((customer) => <div className="customer-row" key={customer.id}><div className="customer-identity"><div className="customer-avatar">{initials(customer.business || customer.name)}</div><div><strong>{customer.name}</strong><span>Added {formatTime(customer.created_at)}</span></div></div><span>{customer.business || '—'}</span><span><span className="sector-pill">{customer.sector}</span></span><span>{customer.phone || '—'}</span><span className="customer-cam-count"><Camera size={14} />{customer.camera_count}</span><button className="icon-button subtle" aria-label={`Remove ${customer.name}`} onClick={() => onDelete(customer)}><MoreHorizontal size={17} /></button></div>)}{!customers.length && <EmptyState icon={Users} title={loading ? 'Loading customers…' : 'No customers yet'} text={loading ? 'Fetching your customer directory.' : 'Add a customer and link their camera fleet.'} action={!loading && <button className="button button-primary button-small" onClick={() => openModal('customer')}><Plus size={14} /> Add customer</button>} />}</section></>;
}

function AlertsPage({ events, loading }) {
  const criticalCount = events.filter((event) => event.severity === 'critical').length;
  return <><PageHeading eyebrow="MONITORING ACTIVITY" title="Alerts" description="Review detections and camera health events from your network." /><div className="alert-summary-strip"><div><span className="summary-strip-icon amber"><Bell size={17} /></span><div><strong>{events.length}</strong><span>Recent events</span></div></div><div><span className="summary-strip-icon red"><ShieldAlert size={17} /></span><div><strong>{criticalCount}</strong><span>Critical events</span></div></div><div><span className="summary-strip-icon green"><Check size={17} /></span><div><strong>Active</strong><span>Alert feed status</span></div></div></div><section className="surface data-surface"><div className="table-toolbar"><div><h2>Event history</h2><p>Most recent camera and system activity</p></div><span className="live-tag"><i /> AUTO REFRESH</span></div>{events.map((event) => <div className="full-event" key={event.id}><ActivityRow event={event} /><span className={`severity-tag ${event.severity}`}>{event.severity}</span></div>)}{!events.length && <EmptyState icon={Bell} title={loading ? 'Loading alerts…' : 'No alerts to review'} text={loading ? 'Fetching recent activity.' : 'Camera detections and health events will appear here.'} />}</section></>;
}

function RecordModal({ type, customers, onClose, onSave }) {
  const isCamera = type === 'camera';
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault();
    setSaving(true); setError('');
    const form = new FormData(event.currentTarget);
    const values = Object.fromEntries(form.entries());
    if (isCamera) values.customer_id = values.customer_id ? Number(values.customer_id) : null;
    try { await onSave(isCamera ? 'cameras' : 'customers', values); }
    catch (requestError) { setError(requestError.message); }
    finally { setSaving(false); }
  }
  useEffect(() => {
    function onKey(event) { if (event.key === 'Escape') onClose(); }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><form className="modal-card" onSubmit={submit}><div className="modal-heading"><div><div className="eyebrow">NETWORK SETUP</div><h2>{isCamera ? 'Add a camera' : 'Add a customer'}</h2><p>{isCamera ? 'Register a device in your monitoring network.' : 'Create a customer profile for your dealership.'}</p></div><button type="button" className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={18} /></button></div>
    {isCamera ? <>
      <Field label="Camera name" name="name" placeholder="e.g. Main entrance" required />
      <div className="form-grid"><Field label="Customer" name="customer_id" as="select"><option value="">Unassigned</option>{customers.map((customer) => <option value={customer.id} key={customer.id}>{customer.business || customer.name}</option>)}</Field><Field label="Connection type" name="source" as="select"><option value="rtsp">RTSP stream</option><option value="onvif">ONVIF device</option><option value="video">Local video file</option><option value="demo">Demo device</option></Field></div>
      <Field label="RTSP URL" name="rtsp_url" placeholder="rtsp://username:password@camera-ip:554/stream" />
      <div className="form-grid"><Field label="Location" name="location" placeholder="e.g. Loading bay" /><Field label="AI monitoring mode" name="ai_mode" as="select"><option value="intrusion">Intrusion detection</option><option value="people_count">People counting</option><option value="vehicle_count">Vehicle counting</option><option value="animal">Animal detection</option><option value="barcode_scan">Barcode scanning</option><option value="warehouse">Warehouse boxes and barcodes</option><option value="health">Camera health</option></Field></div>
    </> : <>
      <Field label="Contact name" name="name" placeholder="e.g. Anil Kumar" required />
      <Field label="Business name" name="business" placeholder="e.g. Green Mart" />
      <div className="form-grid"><Field label="Phone / WhatsApp" name="phone" placeholder="+91 …" /><Field label="Business sector" name="sector" as="select"><option>Retail</option><option>Warehouse</option><option>Construction</option><option>Agriculture</option><option>Residential</option><option>Other</option></Field></div>
    </>}
    {error && <div className="form-error">{error}</div>}<div className="modal-footer"><button type="button" className="button button-secondary" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={saving}>{saving ? 'Saving…' : <><Plus size={15} /> {isCamera ? 'Add camera' : 'Add customer'}</>}</button></div>
  </form></div>;
}

function Field({ label, name, as = 'input', children, ...props }) {
  const Element = as;
  return <label className="form-field"><span>{label}</span><Element name={name} {...props}>{children}</Element></label>;
}

export default App;
