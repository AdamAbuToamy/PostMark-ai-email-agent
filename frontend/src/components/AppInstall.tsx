import {useEffect, useState} from 'react'
import {Download, MonitorSmartphone} from 'lucide-react'
import {FocusPanel} from './Inspector'

interface InstallPrompt extends Event {
  prompt(): Promise<void>
  userChoice: Promise<{outcome: 'accepted' | 'dismissed'}>
}

export function AppInstall() {
  const [prompt, setPrompt] = useState<InstallPrompt | null>(null)
  const [help, setHelp] = useState(false)
  const [notice, setNotice] = useState('')
  const [installed, setInstalled] = useState(() => window.matchMedia('(display-mode: standalone)').matches ||
    !!(navigator as Navigator & {standalone?: boolean}).standalone)
  useEffect(() => {
    const available = (event: Event) => { event.preventDefault(); setPrompt(event as InstallPrompt) }
    const complete = () => { setInstalled(true); setPrompt(null) }
    window.addEventListener('beforeinstallprompt', available)
    window.addEventListener('appinstalled', complete)
    return () => {
      window.removeEventListener('beforeinstallprompt', available)
      window.removeEventListener('appinstalled', complete)
    }
  }, [])
  async function install() {
    if (!prompt) { setHelp(true); return }
    try {
      await prompt.prompt()
      const result = await prompt.userChoice
      setPrompt(null)
      setNotice(result.outcome === 'accepted' ? 'Installation requested. Use the Postmark icon when it appears.' : 'Installation dismissed. You can try again from your browser menu.')
    } catch {
      setPrompt(null)
      setNotice('Use your browser menu to install Postmark or add it to your home screen.')
    }
  }
  return <section className="pm-settings-section pm-app-install" aria-label="Install Postmark">
    <div className="pm-settings-title"><h2><MonitorSmartphone size={19}/> Install Postmark</h2></div>
    {installed&&<span className="pm-status-pill">Installed</span>}
    {!installed && <button type="button" className="v5-small-button" onClick={() => void install()}><Download size={16}/>Install Postmark</button>}
    {notice && <p role="status">{notice}</p>}
    {help && <FocusPanel title="Install Postmark" onClose={() => setHelp(false)}>
      <div className="pm-install-instructions">
        <h3>iPhone or iPad</h3><p>Open this page in Safari. Tap Share, then Add to Home Screen. Choose Open as Web App if offered.</p>
        <h3>Android</h3><p>Open this page in Chrome. In the browser menu, choose Install app or Add to Home screen.</p>
        <h3>Windows</h3><p>Open this page in Edge or Chrome. Use the install icon in the address bar, or the browser menu to install this site as an app.</p>
        <p>The agent continues running on your server. Opening or closing this app does not start or stop it. Internet access to your server is still required.</p>
      </div>
    </FocusPanel>}
  </section>
}
