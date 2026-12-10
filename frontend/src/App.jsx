import { useCallback, useEffect, useState } from 'react'

const tabs = ['片册厅', '线态板', '寄存墙', '对谈席', '节拍卷', '隔离红绿', '综合闸', '试炼单', '运行灯']

const MODES = [
  { 档: 0, 名: '零档', 编号: 'M00', 时序: 'CPOL0/CPHA0', 空闲: '低', 采样: '先采样' },
  { 档: 1, 名: '一档', 编号: 'M01', 时序: 'CPOL0/CPHA1', 空闲: '低', 采样: '后采样' },
  { 档: 2, 名: '二档', 编号: 'M10', 时序: 'CPOL1/CPHA0', 空闲: '高', 采样: '先采样' },
  { 档: 3, 名: '三档', 编号: 'M11', 时序: 'CPOL1/CPHA1', 空闲: '高', 采样: '后采样' },
]

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

export default function App() {
  const [tab, setTab] = useState('片册厅')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [lines, setLines] = useState(null)
  const [regs, setRegs] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [isolation, setIsolation] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [drillTrace, setDrillTrace] = useState(null)
  const [exportText, setExportText] = useState('')
  const [walk, setWalk] = useState(null)
  const [round, setRound] = useState(null)

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '运行灯' || name === '片册厅') await refreshStatus()
        if (name === '片册厅') setCatalog(await api('/api/catalog'))
        if (name === '线态板' || name === '对谈席') {
          setLines(await api('/api/lines'))
          setWave(await api('/api/wave'))
        }
        if (name === '寄存墙') {
          setRegs(await api('/api/regs'))
          await refreshStatus()
        }
        if (name === '节拍卷') {
          setWave(await api('/api/wave'))
          await refreshStatus()
        }
        if (name === '隔离红绿') setIsolation(await api('/api/isolation'))
        if (name === '综合闸') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '试炼单') {
          const d = await api('/api/drills')
          setDrills(d.试炼 || [])
          setDrillTrace(d.痕迹 || null)
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setWave({
        节拍: r.仿真?.节拍 || [],
        摘要: r.仿真?.日志摘要,
        通过: r.仿真?.通过,
        当前档: r.仿真?.当前档,
        档位一致: r.仿真?.档位一致,
        末行时序档: r.仿真?.末态时序档,
      })
      setLimits(r.门槛)
      setFlash(
        `${r.仿真?.日志摘要 || '仿真完成'} · 当前档 ${r.仿真?.当前档} · 档位一致 ${r.仿真?.档位一致 ? '是' : '否'}`,
      )
      await refreshStatus()
      if (tab === '线态板' || tab === '对谈席') setLines(await api('/api/lines'))
      if (tab === '寄存墙') setRegs(await api('/api/regs'))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setLimits(r.门槛)
      setFlash(`${r.综合?.说明 || '综合完成'} · 轮次 ${r.综合?.综合轮次}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function switchMode(mode) {
    setBusy(true)
    setFlash('')
    try {
      // 切档必须跑仿真，页面档名与接口同轮一致
      const r = await api('/api/mode/switch', { method: 'POST', body: JSON.stringify({ 档: mode }) })
      setFlash(
        `切到 ${r.当前档名}（${r.原档}→${r.当前档}）· ${r.结果} · 档位一致 ${
          r.仿真?.档位一致 ? '是' : '否'
        } · 节拍一致 ${r.仿真?.节拍一致 ? '是' : '否'} · 墙面一致 ${r.仿真?.墙面一致 ? '是' : '否'}`,
      )
      await refreshStatus()
      setCatalog(await api('/api/catalog'))
      if (tab === '寄存墙') setRegs(await api('/api/regs'))
      if (tab === '节拍卷') setWave(await api('/api/wave'))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      const row = r.结果
      setDrillRows((prev) => {
        const rest = prev.filter((x) => x.编号 !== row.编号)
        return [...rest, row]
      })
      setDrillTrace(r.痕迹 || null)
      setFlash(`${row.标题} · ${row.核对通过 ? '通过' : '未过'} · 轮次 ${row.轮次} · ${row.说明}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setDrillTrace(r.痕迹 || null)
      setLimits(r.门槛)
      setFlash(
        `整批试炼 · 未过 ${r.未过条数} · 轮次 ${r.轮次} · 仿${r.本轮仿真轮次}/综${r.本轮综合轮次} · ${r.隔离结论 || ''} · 负例 ${
          r.负例 || ''
        } · ${r.整批通过 ? '整批通过' : '整批未过'}`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setFlash(
        `${r.整包通过 ? '片况摘要已导出 · 门闩齐绿' : '片况摘要已导出 · 仍有门闩未过'} · 轮次 ${r.轮次} · 当前档 ${
          r.当前档
        } · 综合轮次 ${r.综合轮次 ?? '-'}`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runIsolation() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/isolation/run', { method: 'POST' })
      setIsolation(r)
      setFlash(
        `${r.结论} · 先红后绿 ${r.先红后绿 ? '是' : '否'} · 负例 ${r.负例} · 轮次 ${r.轮次}${
          (r.问题 || []).length ? ` · 问题：${r.问题.join('；')}` : ''
        }`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runWalk(direction) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/walk/run', { method: 'POST', body: JSON.stringify({ 方向: direction }) })
      setWalk(r)
      setFlash(
        `${direction}走 · 轮次 ${r.轮次} · ${r.整体通过 ? '整体通过' : '整体未过'} · 隔离 ${r.隔离结论} · 四项试炼留痕 ${
          r.四项试炼留痕 ? '是' : '否'
        } · 计数全增 ${r.计数全增 ? '是' : '否'}`,
      )
      setRound(r.收轮 || null)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function beginRound() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/round/begin', { method: 'POST' })
      setRound(r)
      setFlash(`已开轮次 ${r.轮次} · 开始计数 ${JSON.stringify(r.开始计数)}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function endRound() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/round/end', { method: 'POST' })
      setRound(r)
      setFlash(
        `轮次 ${r.轮次} 收口 · 计数全增 ${r.计数全增 ? '是' : '否'} · ${JSON.stringify(r.计数增量)} · 同轮一致 ${
          r.同轮一致 ? '是' : '否'
        }`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const curMode = status?.当前档 ?? 0
  const curModeMeta = MODES[curMode] || MODES[0]

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>片从</h1>
          <span>串行从片观测台 · 装帧与寄存器门闩</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip mode-chip">
            当前档 {curMode} · {curModeMeta.名}
          </span>
          <span className="chip">轮次 {status?.轮次 ?? 0}</span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          <span className="chip">试炼 {status?.试炼次数 ?? 0}</span>
        </div>
      </header>

      <nav className="nav-rail">
        {tabs.map((name) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
      </nav>

      <main className="main">
        {flash && <div className="flash">{flash}</div>}

        {tab === '片册厅' && (
          <section className="panel">
            <h2>片册厅</h2>
            <p className="lead">
              四套时序档从片实例。当前档 {curMode}（{curModeMeta.名}）· 同一时刻只按当前档寄存器册读写。
              切档即跑仿真，页面档名与接口同轮一致。
            </p>
            <div className="toolbar">
              {MODES.map((m) => (
                <button
                  key={m.档}
                  className={`action ${curMode === m.档 ? '' : 'secondary'}`}
                  disabled={busy}
                  onClick={() => switchMode(m.档)}
                >
                  切到{m.名}
                </button>
              ))}
            </div>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('片册厅')}>
                刷新片册
              </button>
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action" disabled={busy} onClick={runIsolation}>
                跑隔离红绿
              </button>
              <button className="action" disabled={busy} onClick={beginRound}>
                开本轮
              </button>
              <button className="action secondary" disabled={busy} onClick={endRound}>
                收本轮
              </button>
              <button className="action" disabled={busy} onClick={exportSummary}>
                导出片况摘要
              </button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>档</th>
                    <th>片名</th>
                    <th>时序档</th>
                    <th>时钟极性</th>
                    <th>采样相位</th>
                    <th>位宽</th>
                    <th>寄存器格</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {MODES.map((meta, idx) => {
                    const p = (catalog?.实例 || [])[idx] || {}
                    const active = curMode === meta.档
                    return (
                      <tr key={meta.编号} className={active ? 'row-active' : ''}>
                        <td>{p.编号 || meta.编号}</td>
                        <td>
                          {meta.档} {active ? <Badge ok text="当前档" /> : <span className="muted">未选中</span>}
                        </td>
                        <td>{p.片名 || meta.名}</td>
                        <td>{meta.时序}</td>
                        <td>{p.时钟极性 || meta.空闲}</td>
                        <td>{p.采样相位 || meta.采样}</td>
                        <td>{p.位宽 || 8}</td>
                        <td>{p.寄存器格 || 8}</td>
                        <td>{p.说明}</td>
                      </tr>
                    )
                  })}
                  {!catalog?.实例?.length && (
                    <tr>
                      <td colSpan={9} className="muted">
                        暂无实例。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <p className="lead" style={{ marginTop: '1rem' }}>
              当前档 {curMode} · 轮次 {status?.轮次 ?? 0} · 本轮增量 仿 {status?.本轮计数增量?.仿真 ?? 0} / 综{' '}
              {status?.本轮计数增量?.综合 ?? 0} / 试炼 {status?.本轮计数增量?.试炼 ?? 0}
            </p>
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}

        {tab === '线态板' && (
          <section className="panel">
            <h2>线态板</h2>
            <p className="lead">片选、时钟、串入串出与忙灯末态。当前档 {curMode}。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('线态板')}>
                刷新线态
              </button>
            </div>
            <div className="wire-board">
              {[
                ['片选', lines?.片选],
                ['时钟', lines?.时钟],
                ['串入', lines?.串入],
                ['串出', lines?.串出],
                ['忙灯', lines?.忙],
              ].map(([name, val]) => (
                <div className="wire" key={name}>
                  <div className="name">{name}</div>
                  <div className="val">{val ?? '-'}</div>
                </div>
              ))}
            </div>
            <p className="lead" style={{ marginTop: '1rem' }}>
              仿真 {lines?.仿真通过 ? <Badge ok text="通过" /> : <Badge ok={false} text="未过或未跑" />}
              {` · 当前档 ${lines?.当前档 ?? '-'} · 末行时序档 ${lines?.末行时序档 ?? '-'} · 档位一致 `}
              {lines?.档位一致 ? <Badge ok text="是" /> : <Badge ok={false} text="否/未跑" />}
            </p>
          </section>
        )}

        {tab === '寄存墙' && (
          <section className="panel">
            <h2>寄存墙</h2>
            <p className="lead">
              八格寄存器末值。墙上数值、当前档 {curMode}（{curModeMeta.名}）与节拍时序档列须同拍一致。
            </p>
            <div className="toolbar">
              {MODES.map((m) => (
                <button
                  key={m.档}
                  className={`action ${curMode === m.档 ? '' : 'secondary'}`}
                  disabled={busy}
                  onClick={() => switchMode(m.档)}
                >
                  切到{m.名}
                </button>
              ))}
              <button className="action secondary" disabled={busy} onClick={() => loadTab('寄存墙')}>
                刷新寄存
              </button>
            </div>
            <div className="kv">
              {[
                ['身份', regs?.身份],
                ['状态', regs?.状态],
                ['控制', regs?.控制],
                ['数据', regs?.数据],
                ['计数', regs?.计数],
                ['标志', regs?.标志],
                ['影子', regs?.影子],
                ['版本', regs?.版本],
              ].map(([k, v]) => (
                <div className="card" key={k}>
                  <div className="k">{k}</div>
                  <div className="v">{v ?? '-'}</div>
                </div>
              ))}
            </div>
            <p className="lead" style={{ marginTop: '0.8rem' }}>
              片册厅当前档 {curMode} · 墙面当前档 {regs?.当前档 ?? '-'} · 末行时序档 {regs?.末行时序档 ?? '-'} ·
              墙面同档 {regs?.墙面同档 ? <Badge ok text="是" /> : <Badge ok={false} text="否/未跑" />} · 档位一致{' '}
              {regs?.档位一致 && regs?.当前档 === curMode ? <Badge ok text="是" /> : <Badge ok={false} text="否/未跑" />} ·
              轮次 {regs?.轮次 ?? '-'}
            </p>
            <div className="scroll" style={{ marginTop: '0.8rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>档</th>
                    <th>身份</th>
                    <th>状态</th>
                    <th>控制</th>
                    <th>数据</th>
                    <th>计数</th>
                    <th>标志</th>
                    <th>影子</th>
                    <th>版本</th>
                  </tr>
                </thead>
                <tbody>
                  {(regs?.各档墙面 || []).map((w, i) => (
                    <tr key={`${w.档}-${i}`} className={w.档 === regs?.当前档 ? 'row-active' : ''}>
                      <td>
                        {w.档} · {w.档名}
                      </td>
                      <td>{w.身份}</td>
                      <td>{w.状态}</td>
                      <td>{w.控制}</td>
                      <td>{w.数据}</td>
                      <td>{w.计数}</td>
                      <td>{w.标志}</td>
                      <td>{w.影子}</td>
                      <td>{w.版本}</td>
                    </tr>
                  ))}
                  {!regs?.各档墙面?.length && (
                    <tr>
                      <td colSpan={9} className="muted">
                        尚无墙面快照，先跑仿真。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="scroll" style={{ marginTop: '1rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>址</th>
                    <th>名</th>
                    <th>可写</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {(regs?.册 || catalog?.寄存器 || []).map((r) => (
                    <tr key={r.址}>
                      <td>{r.址}</td>
                      <td>{r.名}</td>
                      <td>{r.可写}</td>
                      <td>{r.说明}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '对谈席' && (
          <section className="panel">
            <h2>对谈席</h2>
            <p className="lead">主端激励后的读写结果摘要。只看表格，不贴原始数据块。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">节拍行数</div>
                <div className="v">{(wave?.节拍 || []).length}</div>
              </div>
              <div className="card">
                <div className="k">仿真</div>
                <div className="v">{wave?.通过 ? '通过' : '未过'}</div>
              </div>
              <div className="card">
                <div className="k">当前档</div>
                <div className="v">{wave?.当前档 ?? '-'}</div>
              </div>
              <div className="card">
                <div className="k">摘要</div>
                <div className="v" style={{ fontSize: '0.95rem' }}>
                  {wave?.摘要 || '-'}
                </div>
              </div>
            </div>
          </section>
        )}

        {tab === '节拍卷' && (
          <section className="panel">
            <h2>节拍卷</h2>
            <p className="lead">
              仿真节拍表。时序档列须与片册厅当前档一致。片册厅当前档 {curMode} · 节拍卷当前档 {wave?.当前档 ?? '-'} ·
              末行时序档 {wave?.末行时序档 ?? '-'} · 档位一致{' '}
              {wave?.档位一致 && wave?.当前档 === curMode ? (
                <Badge ok text="是" />
              ) : (
                <Badge ok={false} text="否/未跑" />
              )}
            </p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('节拍卷')}>
                刷新节拍
              </button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>节拍</th>
                    <th>时序档</th>
                    <th>片选</th>
                    <th>时钟</th>
                    <th>串入</th>
                    <th>串出</th>
                    <th>忙</th>
                    <th>身份</th>
                    <th>数据</th>
                    <th>标志</th>
                    <th>计数</th>
                  </tr>
                </thead>
                <tbody>
                  {(wave?.节拍 || []).slice(-80).map((r) => (
                    <tr key={r.节拍}>
                      <td>{r.节拍}</td>
                      <td>{r.时序档}</td>
                      <td>{r.片选}</td>
                      <td>{r.时钟}</td>
                      <td>{r.串入}</td>
                      <td>{r.串出}</td>
                      <td>{r.忙}</td>
                      <td>{r.身份}</td>
                      <td>{r.数据}</td>
                      <td>{r.标志}</td>
                      <td>{r.计数}</td>
                    </tr>
                  ))}
                  {!wave?.节拍?.length && (
                    <tr>
                      <td colSpan={11} className="muted">
                        尚无节拍，先跑仿真。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '隔离红绿' && (
          <section className="panel">
            <h2>隔离红绿</h2>
            <p className="lead">
              先旧版红态（切档把邻档写花），后新版绿态（同激励下邻档原样），再负例（邻档被人为改动须检出）。同一轮内先后可辨。
            </p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runIsolation}>
                跑隔离红绿
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('隔离红绿')}>
                刷新
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">结论</div>
                <div className="v">
                  {isolation?.结论 ? (
                    <Badge ok={isolation.结论 === '隔离成立'} text={isolation.结论} />
                  ) : (
                    '未跑'
                  )}
                </div>
              </div>
              <div className="card">
                <div className="k">先红后绿</div>
                <div className="v">
                  {isolation?.先红后绿 ? <Badge ok text="是" /> : <Badge ok={false} text="否/未跑" />}
                </div>
              </div>
              <div className="card">
                <div className="k">负例</div>
                <div className="v">
                  {isolation?.负例 ? (
                    <Badge ok={isolation.负例 === 'DETECTED'} text={isolation.负例} />
                  ) : (
                    '未跑'
                  )}
                </div>
              </div>
              <div className="card">
                <div className="k">轮次</div>
                <div className="v">{isolation?.轮次 ?? '-'}</div>
              </div>
            </div>
            <div className="scroll" style={{ marginTop: '0.8rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>序号</th>
                    <th>类型</th>
                    <th>时机</th>
                    <th>轮次</th>
                    <th>判定</th>
                    <th>证据</th>
                  </tr>
                </thead>
                <tbody>
                  {(isolation?.证据 || []).map((e) => (
                    <tr key={e.序号} className={e.判定 === 'RED' ? 'row-red' : e.判定 === 'GREEN' ? 'row-green' : ''}>
                      <td>{e.序号}</td>
                      <td>{e.类型}</td>
                      <td>{e.时机}</td>
                      <td>{e.轮次}</td>
                      <td>
                        <Badge
                          ok={e.判定 === 'GREEN' || e.判定 === 'DETECTED'}
                          text={e.判定}
                        />
                      </td>
                      <td style={{ fontSize: '0.8rem' }}>{JSON.stringify(e.证据, null, 0)}</td>
                    </tr>
                  ))}
                  {!isolation?.证据?.length && (
                    <tr>
                      <td colSpan={6} className="muted">
                        尚无证据，先跑隔离红绿。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {(isolation?.问题 || []).length > 0 && (
              <p className="lead" style={{ color: 'var(--bad)', marginTop: '0.7rem' }}>
                问题：{isolation.问题.join('；')}
              </p>
            )}
          </section>
        )}

        {tab === '综合闸' && (
          <section className="panel">
            <h2>综合闸</h2>
            <p className="lead">综合锁存检查、同轮一致与档位隔离门闩。五门须同轮可齐；旧综合不得冒充本轮。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSynth}>
                跑综合
              </button>
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('综合闸')}>
                刷新门闩
              </button>
            </div>
            <div className="kv">
              {Object.entries(limits || {}).map(([name, g]) => (
                <div className="card" key={name}>
                  <div className="k">
                    {name} {g.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}
                  </div>
                  <div className="v" style={{ fontSize: '0.92rem', fontWeight: 500 }}>
                    {g.说明}
                    {g.实际毫秒 != null ? ` · ${g.实际毫秒} ms` : ''}
                    {g.实际 != null && g.实际毫秒 == null ? ` · 实际 ${g.实际}` : ''}
                    {g.仿真轮次 != null && g.综合轮次 != null ? ` · 仿${g.仿真轮次}/综${g.综合轮次}` : ''}
                  </div>
                </div>
              ))}
              {!limits && <p className="muted">尚未拉取门闩。</p>}
            </div>
          </section>
        )}

        {tab === '试炼单' && (
          <section className="panel">
            <h2>试炼单</h2>
            <p className="lead">
              内置装帧、读写、释放与标志类试炼。写数据读回、身份读回、连续两笔写、整包仿真收口四项须在本轮留痕。
            </p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runAllDrills}>
                跑全部试炼
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('试炼单')}>
                刷新列表
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">本轮必做留痕</div>
                <div className="v">{drillTrace?.必做齐全 ? <Badge ok text="齐" /> : <Badge ok={false} text="缺" />}</div>
              </div>
              <div className="card">
                <div className="k">本轮痕迹条数</div>
                <div className="v">{(drillTrace?.痕迹 || []).filter((t) => t.轮次 === drillTrace?.轮次).length}</div>
              </div>
              <div className="card">
                <div className="k">轮次</div>
                <div className="v">{drillTrace?.轮次 ?? '-'}</div>
              </div>
            </div>
            <div className="scroll" style={{ marginTop: '0.8rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>标题</th>
                    <th>说明</th>
                    <th>期望</th>
                    <th>结果</th>
                    <th>轮次</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {drills.map((d) => {
                    const hit = drillRows.find((x) => x.编号 === d.编号)
                    return (
                      <tr key={d.编号}>
                        <td>{d.编号}</td>
                        <td>{d.标题}</td>
                        <td>{d.说明}</td>
                        <td>{d.期望}</td>
                        <td>
                          {hit ? (
                            <Badge ok={hit.核对通过} text={hit.核对通过 ? '通过' : '未过'} />
                          ) : (
                            <span className="muted">未跑</span>
                          )}
                        </td>
                        <td>{hit?.轮次 ?? '-'}</td>
                        <td>
                          <button className="action secondary" disabled={busy} onClick={() => runDrill(d.编号)}>
                            跑试炼
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {(drillTrace?.痕迹 || []).length > 0 && (
              <div className="scroll" style={{ marginTop: '0.8rem' }}>
                <table>
                  <thead>
                    <tr>
                      <th>轮次</th>
                      <th>编号</th>
                      <th>档</th>
                      <th>时间</th>
                      <th>结果</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {drillTrace.痕迹.slice(-20).map((t, i) => (
                      <tr key={i}>
                        <td>{t.轮次}</td>
                        <td>{t.编号}</td>
                        <td>{t.档}</td>
                        <td>{t.时间}</td>
                        <td>
                          <Badge ok={t.结果 === '通过'} text={t.结果} />
                        </td>
                        <td>{t.说明}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === '运行灯' && (
          <section className="panel">
            <h2>运行灯</h2>
            <p className="lead">{status?.说明 || '服务计数与工具就绪。'}</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('运行灯')}>
                刷新运行灯
              </button>
              <button className="action" disabled={busy} onClick={beginRound}>
                开本轮
              </button>
              <button className="action secondary" disabled={busy} onClick={endRound}>
                收本轮
              </button>
              <button className="action" disabled={busy} onClick={() => runWalk('正')}>
                正走
              </button>
              <button className="action" disabled={busy} onClick={() => runWalk('反')}>
                反走
              </button>
              <button className="action" disabled={busy} onClick={exportSummary}>
                导出片况摘要
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">当前档</div>
                <div className="v">
                  {status?.当前档 ?? 0} · {status?.当前档名 || curModeMeta.名}
                </div>
              </div>
              <div className="card">
                <div className="k">轮次</div>
                <div className="v">{status?.轮次 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">仿真次数</div>
                <div className="v">{status?.仿真次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">综合次数</div>
                <div className="v">{status?.综合次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">试炼次数</div>
                <div className="v">{status?.试炼次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">隔离次数</div>
                <div className="v">{status?.隔离次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">进程异常</div>
                <div className="v">{status?.进程异常 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">本轮增量</div>
                <div className="v" style={{ fontSize: '0.95rem' }}>
                  仿 {status?.本轮计数增量?.仿真 ?? 0} / 综 {status?.本轮计数增量?.综合 ?? 0} / 试炼{' '}
                  {status?.本轮计数增量?.试炼 ?? 0}
                </div>
              </div>
            </div>
            {(status?.本轮隔离结论 || round?.隔离结论) && (
              <p className="lead" style={{ marginTop: '0.8rem' }}>
                本轮隔离：{(status?.本轮隔离结论 || round?.隔离结论)?.结论} · 红先于绿{' '}
                {(status?.本轮隔离结论 || round?.隔离结论)?.红先于绿 ? '是' : '否'} · 负例{' '}
                {(status?.本轮隔离结论 || round?.隔离结论)?.负例 || '-'}
              </p>
            )}
            {walk && (
              <div className="scroll" style={{ marginTop: '0.8rem' }}>
                <p className="lead">
                  {walk.方向}走 · 轮次 {walk.轮次} · 顺序 {walk.步骤顺序.join(' → ')} ·{' '}
                  <Badge ok={walk.整体通过} text={walk.整体通过 ? '整体通过' : '整体未过'} /> · 计数全增{' '}
                  {walk.计数全增 ? '是' : '否'}
                </p>
                <table>
                  <thead>
                    <tr>
                      <th>序号</th>
                      <th>步骤</th>
                      <th>轮次</th>
                      <th>耗时毫秒</th>
                    </tr>
                  </thead>
                  <tbody>
                    {walk.步骤.map((s) => (
                      <tr key={s.序号}>
                        <td>{s.序号}</td>
                        <td>{s.步骤}</td>
                        <td>{s.轮次}</td>
                        <td>{s.耗时毫秒}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}
      </main>
    </div>
  )
}
