const manifest = { name: "Decky Mod 管理器" };
const ROUTE_BASE = "/decky-mod-manager";
const API_VERSION = 2;
const internalAPIConnection =
    window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit;
if (!internalAPIConnection) {
    throw new Error("[@decky/api]: Decky Loader API not initialized.");
}
let api;
try {
    api = internalAPIConnection.connect(API_VERSION, manifest.name);
} catch {
    api = internalAPIConnection.connect(1, manifest.name);
}

const getState = api.callable("get_state");
const syncDisplayMeta = api.callable("sync_display_meta");
const toggleMod = api.callable("toggle_mod");
const changeModTarget = api.callable("change_mod_target");
const deleteMod = api.callable("delete_mod");
const disableAll = api.callable("disable_all");
const scanLocalFiles = api.callable("scan_local_files");
const importLocalFile = api.callable("import_local_file");
const setWebEnabled = api.callable("set_web_enabled");

const React = window.SP_REACT;
const DFL = window.DFL;
const h = React.createElement;

const ENGINE_STYLE = {
    "UE4/UE5": { bg: "rgba(26, 159, 255, 0.24)", fg: "#7dd3fc", border: "rgba(125, 211, 252, 0.35)" },
    "RE Engine": { bg: "rgba(251, 146, 60, 0.24)", fg: "#fdba74", border: "rgba(253, 186, 116, 0.35)" },
    Unity: { bg: "rgba(45, 212, 191, 0.22)", fg: "#5eead4", border: "rgba(94, 234, 212, 0.35)" },
    Creation: { bg: "rgba(192, 132, 252, 0.22)", fg: "#d8b4fe", border: "rgba(216, 180, 254, 0.35)" },
    "通用 PC": { bg: "rgba(148, 163, 184, 0.22)", fg: "#cbd5e1", border: "rgba(203, 213, 225, 0.28)" },
};

function engineBadgeStyle(engine) {
    const s = ENGINE_STYLE[engine] || ENGINE_STYLE["通用 PC"];
    return {
        display: "inline-flex",
        alignItems: "center",
        padding: "2px 7px",
        borderRadius: "999px",
        fontSize: "10px",
        fontWeight: 600,
        letterSpacing: "0.2px",
        background: s.bg,
        color: s.fg,
        border: `1px solid ${s.border}`,
        whiteSpace: "nowrap",
    };
}

function fmtSize(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    let v = bytes;
    while (v >= 1024 && i < units.length - 1) {
        v /= 1024;
        i++;
    }
    return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

function shortTitle(name, maxLen = 18) {
    if (!name) return "";
    // Strip overly long English subtitle after dash if Chinese title is already present
    let s = String(name).trim();
    if (/[\u4e00-\u9fff]/.test(s) && s.includes("–")) {
        s = s.split("–")[0].trim();
    } else if (/[\u4e00-\u9fff]/.test(s) && s.includes(" -")) {
        s = s.split(" -")[0].trim();
    }
    return s.length > maxLen ? s.slice(0, maxLen - 1) + "…" : s;
}

function detectFocusedAppId() {
    try {
        const running = DFL?.Router?.MainRunningApp?.appid;
        if (running) return String(running);
    } catch {}
    try {
        const href = String(window.location?.href || "");
        const m = href.match(/\/library\/app\/(\d+)/);
        if (m) return m[1];
    } catch {}
    return "";
}

function collectSteamAppMeta(games) {
    const meta = {};
    let count = 0;
    try {
        const store = window.appStore;
        if (!store?.GetAppOverviewByAppID) return { meta, count };
        for (const g of games || []) {
            const numId = Number(g.appid);
            if (!Number.isFinite(numId) || numId <= 0) continue;
            const ov = store.GetAppOverviewByAppID(numId);
            if (ov) {
                meta[String(g.appid)] = {
                    display_name: ov.display_name || g.name,
                    last_played: ov.rt_last_time_played || 0,
                };
                count++;
            }
        }
    } catch {}
    return { meta, count };
}

function enrichGamesLocally(games) {
    const { meta } = collectSteamAppMeta(games);
    const enriched = (games || []).map((g) => {
        const m = meta[String(g.appid)];
        return {
            ...g,
            name: m?.display_name || g.name,
            last_played: m?.last_played || g.last_played || 0,
        };
    });
    enriched.sort((a, b) => {
        if ((b.last_played || 0) !== (a.last_played || 0)) {
            return (b.last_played || 0) - (a.last_played || 0);
        }
        return (a.name || "").localeCompare(b.name || "");
    });
    return { enriched, meta };
}

function artUrl(localBase, gameId, kind) {
    const base = localBase || "http://127.0.0.1:18899";
    return `${base}/api/art/${encodeURIComponent(gameId)}/${kind}`;
}

function GameIcon({ localBase, game, size = 32, radius = 6 }) {
    const [failed, setFailed] = React.useState(false);
    React.useEffect(() => setFailed(false), [game?.id]);

    if (!game || (!game.has_icon && !game.has_hero) || failed) {
        return h(
            "div",
            {
                style: {
                    width: `${size}px`,
                    height: `${size}px`,
                    borderRadius: `${radius}px`,
                    background: "linear-gradient(135deg, #25364a, #172330)",
                    border: "1px solid rgba(255,255,255,0.12)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    fontSize: `${Math.max(11, Math.round(size * 0.45))}px`,
                    fontWeight: 700,
                    color: "#9cc9f5",
                    flexShrink: 0,
                },
            },
            (game?.name || "M").slice(0, 1).toUpperCase()
        );
    }

    return h("img", {
        src: artUrl(localBase, game.id, "icon"),
        onError: () => setFailed(true),
        style: {
            width: `${size}px`,
            height: `${size}px`,
            borderRadius: `${radius}px`,
            objectFit: "cover",
            flexShrink: 0,
            boxShadow: "0 2px 8px rgba(0,0,0,0.45)",
            border: "1px solid rgba(255,255,255,0.16)",
            background: "#131c26",
        },
    });
}

function GameHeroCard({ localBase, game, compact = false }) {
    const [heroFailed, setHeroFailed] = React.useState(false);
    React.useEffect(() => setHeroFailed(false), [game?.id]);
    if (!game) return null;

    const height = compact ? 114 : 164;
    const hasHero = (game.has_hero || game.has_icon) && !heroFailed;

    return h(
        "div",
        {
            style: {
                position: "relative",
                height: `${height}px`,
                borderRadius: compact ? "10px" : "12px",
                overflow: "hidden",
                border: "1px solid rgba(255,255,255,0.12)",
                background: "linear-gradient(135deg, #1b2c40 0%, #0f1722 100%)",
                boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
                marginBottom: compact ? "6px" : "14px",
            },
        },
        hasHero &&
            h("img", {
                src: artUrl(localBase, game.id, "hero"),
                onError: () => setHeroFailed(true),
                style: {
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    objectFit: "cover",
                    objectPosition: "center 25%",
                    filter: "brightness(0.78) saturate(1.08)",
                },
            }),
        h("div", {
            style: {
                position: "absolute",
                inset: 0,
                background: compact
                    ? "linear-gradient(180deg, rgba(12,18,26,0.18) 0%, rgba(12,18,26,0.84) 68%, rgba(12,18,26,0.96) 100%)"
                    : "linear-gradient(180deg, rgba(12,18,26,0.14) 0%, rgba(12,18,26,0.78) 65%, rgba(12,18,26,0.96) 100%)",
            },
        }),
        h(
            "div",
            {
                style: {
                    position: "absolute",
                    left: compact ? "10px" : "18px",
                    right: compact ? "10px" : "18px",
                    bottom: compact ? "9px" : "14px",
                    display: "flex",
                    alignItems: "center",
                    gap: compact ? "10px" : "14px",
                },
            },
            h(GameIcon, {
                localBase,
                game,
                size: compact ? 40 : 56,
                radius: compact ? 8 : 10,
            }),
            h(
                "div",
                { style: { minWidth: 0, flex: 1 } },
                h(
                    "div",
                    {
                        style: {
                            fontSize: compact ? "14px" : "20px",
                            fontWeight: 700,
                            color: "#f1f5f9",
                            lineHeight: "1.25",
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            textShadow: "0 1px 6px rgba(0,0,0,0.8)",
                        },
                    },
                    shortTitle(game.name, compact ? 18 : 34)
                ),
                h(
                    "div",
                    {
                        style: {
                            display: "flex",
                            alignItems: "center",
                            flexWrap: "wrap",
                            gap: "6px",
                            marginTop: compact ? "4px" : "6px",
                        },
                    },
                    h("span", { style: engineBadgeStyle(game.engine) }, game.engine),
                    h(
                        "span",
                        {
                            style: {
                                display: "inline-flex",
                                alignItems: "center",
                                padding: "2px 7px",
                                borderRadius: "999px",
                                fontSize: "10px",
                                fontWeight: 600,
                                background:
                                    game.enabled_count > 0
                                        ? "rgba(34, 197, 94, 0.24)"
                                        : "rgba(255, 255, 255, 0.12)",
                                color: game.enabled_count > 0 ? "#86efac" : "#cbd5e1",
                                border:
                                    game.enabled_count > 0
                                        ? "1px solid rgba(134, 239, 172, 0.35)"
                                        : "1px solid rgba(255,255,255,0.14)",
                            },
                        },
                        `${game.enabled_count}/${game.mod_count} 已启用`
                    ),
                    !compact &&
                        h(
                            "span",
                            {
                                style: {
                                    fontSize: "11px",
                                    color: "rgba(226,232,240,0.75)",
                                    overflow: "hidden",
                                    textOverflow: "ellipsis",
                                    whiteSpace: "nowrap",
                                },
                            },
                            `默认部署：${game.targets?.[0]?.label || "游戏根目录"}`
                        )
                )
            )
        )
    );
}

function VisualGameRow({ localBase, game, active, onSelect }) {
    const [focused, setFocused] = React.useState(false);
    return h(
        DFL.Focusable,
        {
            onActivate: () => onSelect(game.id),
            onClick: () => onSelect(game.id),
            onFocusWithin: (f) => setFocused(!!f),
            style: {
                display: "flex",
                alignItems: "center",
                gap: "10px",
                padding: "7px 9px",
                borderRadius: "8px",
                cursor: "pointer",
                marginBottom: "5px",
                transition: "background 0.12s, border-color 0.12s, transform 0.1s",
                background: focused
                    ? "rgba(26, 159, 255, 0.26)"
                    : active
                    ? "rgba(26, 159, 255, 0.15)"
                    : "rgba(255, 255, 255, 0.045)",
                border: focused
                    ? "1px solid #38bdf8"
                    : active
                    ? "1px solid rgba(56, 189, 248, 0.55)"
                    : "1px solid rgba(255, 255, 255, 0.08)",
                transform: focused ? "scale(1.01)" : "none",
            },
        },
        h(GameIcon, { localBase, game, size: 32, radius: 6 }),
        h(
            "div",
            { style: { minWidth: 0, flex: 1 } },
            h(
                "div",
                {
                    style: {
                        fontSize: "12.5px",
                        fontWeight: active ? 700 : 600,
                        color: "#f1f5f9",
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                    },
                },
                shortTitle(game.name, 20)
            ),
            h(
                "div",
                {
                    style: {
                        display: "flex",
                        alignItems: "center",
                        gap: "6px",
                        marginTop: "2px",
                    },
                },
                h("span", { style: engineBadgeStyle(game.engine) }, game.engine),
                h(
                    "span",
                    { style: { fontSize: "10.5px", color: "rgba(203,213,225,0.72)" } },
                    game.mod_count > 0 ? `${game.enabled_count}/${game.mod_count} Mod` : "暂无 Mod"
                )
            )
        ),
        active &&
            h(
                "span",
                { style: { fontSize: "13px", color: "#38bdf8", fontWeight: 700 } },
                "✓"
            )
    );
}

// Shared state bus so QAM and FullPage stay in sync
let sharedSelectedGameId = "";
let metaSyncedOnce = false;

async function fetchAndEnrichState(rescan = false) {
    const res = await getState(rescan);
    if (!res || res.ok === false) return res;
    const { enriched, meta } = enrichGamesLocally(res.games || []);
    if (!metaSyncedOnce && Object.keys(meta).length > 0) {
        metaSyncedOnce = true;
        void syncDisplayMeta(meta).catch(() => {});
    }
    return { ...res, games: enriched };
}

function openFullPage(gameId) {
    if (gameId) sharedSelectedGameId = gameId;
    try {
        DFL.Navigation.Navigate(ROUTE_BASE);
        DFL.Navigation.CloseSideMenus();
    } catch {}
}

function QuickPanel() {
    const [data, setData] = React.useState(null);
    const [selectedGameId, setSelectedGameId] = React.useState(sharedSelectedGameId);
    const [pickerOpen, setPickerOpen] = React.useState(false);
    const [busy, setBusy] = React.useState(false);
    const [status, setStatus] = React.useState("");
    const [error, setError] = React.useState("");
    const [manageMode, setManageMode] = React.useState(false);
    const [confirmDeleteId, setConfirmDeleteId] = React.useState("");
    const [showInbox, setShowInbox] = React.useState(false);
    const [inboxFiles, setInboxFiles] = React.useState([]);
    const initializedRef = React.useRef(false);

    const pickDefaultGame = React.useCallback((games, prevId) => {
        if (!Array.isArray(games) || !games.length) return "";
        if (!initializedRef.current) {
            initializedRef.current = true;
            const focused = detectFocusedAppId();
            if (focused) {
                const hit = games.find((g) => String(g.appid) === focused);
                if (hit) {
                    sharedSelectedGameId = hit.id;
                    return hit.id;
                }
            }
            if (sharedSelectedGameId && games.some((g) => g.id === sharedSelectedGameId)) {
                return sharedSelectedGameId;
            }
        }
        if (prevId && games.some((g) => g.id === prevId)) return prevId;
        sharedSelectedGameId = games[0].id;
        return games[0].id;
    }, []);

    const refresh = React.useCallback(
        async (rescan = false) => {
            setError("");
            try {
                const res = await fetchAndEnrichState(rescan);
                if (res && res.ok !== false) {
                    setData(res);
                    setSelectedGameId((prev) => pickDefaultGame(res.games || [], prev));
                } else if (res?.error) {
                    setError(res.error);
                }
            } catch (err) {
                setError(err instanceof Error ? err.message : String(err));
            }
        },
        [pickDefaultGame]
    );

    React.useEffect(() => {
        void refresh(true);
    }, [refresh]);

    const games = data?.games || [];
    const currentGame = games.find((g) => g.id === selectedGameId) || games[0] || null;
    const localBase = data?.local_url || "http://127.0.0.1:18899";

    const runAction = async (fn, okMsg) => {
        if (busy) return;
        setBusy(true);
        setError("");
        setStatus("");
        try {
            const raw = await fn();
            if (raw && raw.ok !== false) {
                if (raw.games) {
                    const { enriched } = enrichGamesLocally(raw.games);
                    setData({ ...raw, games: enriched });
                }
                if (okMsg) setStatus(okMsg);
            } else {
                setError(raw?.error || "操作失败");
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : String(err));
        } finally {
            setBusy(false);
        }
    };

    const targetLabelOf = (tid) => {
        const found = (currentGame?.targets || []).find((t) => t.id === tid);
        return found ? found.label : tid;
    };

    const handleSelectGame = (gid) => {
        sharedSelectedGameId = gid;
        setSelectedGameId(gid);
        setPickerOpen(false);
        setConfirmDeleteId("");
        setStatus("");
    };

    const handleScanInbox = async () => {
        setShowInbox(true);
        setBusy(true);
        setError("");
        try {
            const res = await scanLocalFiles();
            if (res && res.ok) {
                setInboxFiles(res.files || []);
                setStatus(
                    (res.files || []).length
                        ? `扫描到 ${res.files.length} 个 Mod 文件`
                        : "下载目录暂无可导入的 Mod 文件"
                );
            } else {
                setError(res?.error || "扫描失败");
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : String(err));
        } finally {
            setBusy(false);
        }
    };

    return h(
        React.Fragment,
        null,
        h(
            DFL.PanelSection,
            null,
            currentGame
                ? h(
                      DFL.PanelSectionRow,
                      null,
                      h(GameHeroCard, { localBase, game: currentGame, compact: true })
                  )
                : h(
                      DFL.PanelSectionRow,
                      null,
                      h(
                          "div",
                          { style: { fontSize: "12px", opacity: 0.72, padding: "8px 0" } },
                          data ? "未检测到已安装的游戏" : "正在扫描已安装的游戏与封面..."
                      )
                  ),
            h(
                DFL.PanelSectionRow,
                null,
                h(
                    DFL.ButtonItem,
                    {
                        layout: "below",
                        disabled: busy || !currentGame,
                        onClick: () => openFullPage(currentGame?.id),
                    },
                    "打开全屏 Mod 管理器"
                )
            ),
            games.length > 1 &&
                h(
                    DFL.PanelSectionRow,
                    null,
                    h(
                        DFL.ButtonItem,
                        {
                            layout: "below",
                            disabled: busy,
                            onClick: () => setPickerOpen((v) => !v),
                        },
                        pickerOpen ? "收起游戏列表 ▲" : `切换游戏（共 ${games.length} 款）▼`
                    )
                ),
            pickerOpen &&
                h(
                    DFL.PanelSectionRow,
                    null,
                    h(
                        "div",
                        { style: { paddingTop: "4px", paddingBottom: "2px" } },
                        games.map((g) =>
                            h(VisualGameRow, {
                                key: g.id,
                                localBase,
                                game: g,
                                active: g.id === currentGame?.id,
                                onSelect: handleSelectGame,
                            })
                        )
                    )
                ),
            status &&
                h(
                    DFL.PanelSectionRow,
                    null,
                    h(
                        "div",
                        {
                            style: {
                                fontSize: "11.5px",
                                color: "#4ade80",
                                background: "rgba(34,197,94,0.12)",
                                border: "1px solid rgba(74,222,128,0.28)",
                                borderRadius: "7px",
                                padding: "6px 8px",
                                marginTop: "4px",
                            },
                        },
                        status
                    )
                ),
            error &&
                h(
                    DFL.PanelSectionRow,
                    null,
                    h(
                        "div",
                        {
                            style: {
                                fontSize: "11.5px",
                                color: "#fca5a5",
                                background: "rgba(239,68,68,0.14)",
                                border: "1px solid rgba(248,113,113,0.3)",
                                borderRadius: "7px",
                                padding: "6px 8px",
                                marginTop: "4px",
                            },
                        },
                        error
                    )
                )
        ),

        currentGame &&
            h(
                DFL.PanelSection,
                { title: `已导入 Mod（${currentGame.enabled_count}/${currentGame.mod_count}）` },
                currentGame.mods.length === 0
                    ? h(
                          DFL.PanelSectionRow,
                          null,
                          h(
                              "div",
                              {
                                  style: {
                                      fontSize: "11.5px",
                                      color: "rgba(203,213,225,0.75)",
                                      background: "rgba(255,255,255,0.035)",
                                      border: "1px dashed rgba(255,255,255,0.12)",
                                      borderRadius: "8px",
                                      padding: "10px",
                                      lineHeight: "1.5",
                                  },
                              },
                              "当前游戏暂无 Mod。电脑浏览器打开下方局域网地址，拖入压缩包即可同步到此列表。"
                          )
                      )
                    : currentGame.mods.map((mod) => {
                          const conflict =
                              mod.conflicts && mod.conflicts.length
                                  ? ` · ⚠与 ${mod.conflicts.join("、")} 冲突`
                                  : "";
                          return h(
                              React.Fragment,
                              { key: mod.id },
                              h(
                                  DFL.PanelSectionRow,
                                  null,
                                  h(DFL.ToggleField, {
                                      label: mod.name,
                                      description: `${targetLabelOf(mod.target_id)} · ${mod.file_count} 文件 · ${fmtSize(
                                          mod.size_bytes
                                      )}${conflict}`,
                                      checked: !!mod.enabled,
                                      disabled: busy,
                                      onChange: (val) =>
                                          void runAction(
                                              () => toggleMod(currentGame.id, mod.id, val),
                                              `${val ? "已启用" : "已禁用"}：${mod.name}`
                                          ),
                                  })
                              ),
                              manageMode &&
                                  h(
                                      DFL.PanelSectionRow,
                                      null,
                                      h(
                                          "div",
                                          { style: { display: "flex", gap: "6px", paddingBottom: "4px" } },
                                          currentGame.targets.length > 1 &&
                                              h(
                                                  DFL.ButtonItem,
                                                  {
                                                      layout: "below",
                                                      disabled: busy,
                                                      onClick: () => {
                                                          const idx = currentGame.targets.findIndex(
                                                              (t) => t.id === mod.target_id
                                                          );
                                                          const nxt =
                                                              currentGame.targets[
                                                                  (idx + 1) % currentGame.targets.length
                                                              ];
                                                          void runAction(
                                                              () =>
                                                                  changeModTarget(
                                                                      currentGame.id,
                                                                      mod.id,
                                                                      nxt.id
                                                                  ),
                                                              `已切换部署位置：${nxt.label}`
                                                          );
                                                      },
                                                  },
                                                  "切换路径"
                                              ),
                                          h(
                                              DFL.ButtonItem,
                                              {
                                                  layout: "below",
                                                  disabled: busy,
                                                  onClick: () => {
                                                      if (confirmDeleteId !== mod.id) {
                                                          setConfirmDeleteId(mod.id);
                                                          setStatus(`再点一次确认删除「${mod.name}」`);
                                                          return;
                                                      }
                                                      setConfirmDeleteId("");
                                                      void runAction(
                                                          () => deleteMod(currentGame.id, mod.id),
                                                          `已删除：${mod.name}`
                                                      );
                                                  },
                                              },
                                              confirmDeleteId === mod.id ? "确认删除" : "删除"
                                          )
                                      )
                                  )
                          );
                      }),
                currentGame.mods.length > 0 &&
                    h(
                        DFL.PanelSectionRow,
                        null,
                        h(DFL.ToggleField, {
                            label: "管理模式（换路径 / 删除）",
                            checked: manageMode,
                            onChange: (v) => {
                                setManageMode(v);
                                setConfirmDeleteId("");
                            },
                        })
                    ),
                currentGame.enabled_count > 0 &&
                    h(
                        DFL.PanelSectionRow,
                        null,
                        h(
                            DFL.ButtonItem,
                            {
                                layout: "below",
                                disabled: busy,
                                onClick: () =>
                                    void runAction(
                                        () => disableAll(currentGame.id),
                                        `已恢复「${shortTitle(currentGame.name, 16)}」原版文件`
                                    ),
                            },
                            "全部禁用并恢复原版"
                        )
                    )
            ),

        h(
            DFL.PanelSection,
            { title: "传包与导入" },
            h(
                DFL.PanelSectionRow,
                null,
                h(
                    "div",
                    {
                        style: {
                            background: "rgba(255,255,255,0.04)",
                            border: "1px solid rgba(255,255,255,0.08)",
                            borderRadius: "8px",
                            padding: "8px 10px",
                            marginBottom: "4px",
                            fontSize: "11.5px",
                            lineHeight: "1.5",
                        },
                    },
                    h(
                        "div",
                        { style: { display: "flex", alignItems: "center", gap: "6px" } },
                        h("span", {
                            style: {
                                width: "7px",
                                height: "7px",
                                borderRadius: "50%",
                                background: data?.web_enabled ? "#4ade80" : "#64748b",
                                display: "inline-block",
                            },
                        }),
                        h(
                            "strong",
                            { style: { color: "#e2e8f0" } },
                            data?.web_enabled ? "局域网传包在线" : "局域网传包已暂停"
                        )
                    ),
                    data?.web_enabled &&
                        h(
                            "div",
                            {
                                style: {
                                    color: "#7dd3fc",
                                    fontFamily: "monospace",
                                    marginTop: "2px",
                                    fontSize: "12px",
                                },
                            },
                            data?.web_url || ""
                        )
                )
            ),
            h(
                DFL.PanelSectionRow,
                null,
                h(DFL.ToggleField, {
                    label: "局域网网页传包",
                    checked: !!data?.web_enabled,
                    disabled: busy,
                    onChange: (val) =>
                        void runAction(
                            () => setWebEnabled(val),
                            val ? "局域网传包服务已开启" : "局域网传包服务已暂停"
                        ),
                })
            ),
            h(
                DFL.PanelSectionRow,
                null,
                h(
                    DFL.ButtonItem,
                    {
                        layout: "below",
                        disabled: busy || !currentGame,
                        onClick: () => void handleScanInbox(),
                    },
                    "扫描掌机下载目录导入"
                )
            ),
            showInbox &&
                inboxFiles.map((f) =>
                    h(
                        DFL.PanelSectionRow,
                        { key: f.path },
                        h(
                            DFL.ButtonItem,
                            {
                                layout: "below",
                                disabled: busy || !currentGame,
                                description: `${f.dir} · ${fmtSize(f.size_bytes)}`,
                                onClick: () =>
                                    void runAction(
                                        () => importLocalFile(currentGame.id, f.path, "auto", true),
                                        `已导入并启用：${f.name}`
                                    ),
                            },
                            `导入：${f.name}`
                        )
                    )
                )
        )
    );
}

function FullGamePane({ game, localBase, busy, status, error, onAction, onRefresh }) {
    const [confirmDeleteId, setConfirmDeleteId] = React.useState("");
    const [inboxFiles, setInboxFiles] = React.useState(null);

    React.useEffect(() => {
        setConfirmDeleteId("");
        setInboxFiles(null);
    }, [game?.id]);

    if (!game) return null;

    const targetLabelOf = (tid) => {
        const found = (game.targets || []).find((t) => t.id === tid);
        return found ? found.label : tid;
    };

    const handleScan = async () => {
        try {
            const res = await scanLocalFiles();
            if (res && res.ok) setInboxFiles(res.files || []);
        } catch {}
    };

    return h(
        "div",
        { style: { padding: "4px 6px 36px" } },
        h(GameHeroCard, { localBase, game, compact: false }),

        status &&
            h(
                "div",
                {
                    style: {
                        fontSize: "12.5px",
                        color: "#4ade80",
                        background: "rgba(34,197,94,0.12)",
                        border: "1px solid rgba(74,222,128,0.28)",
                        borderRadius: "8px",
                        padding: "8px 12px",
                        marginBottom: "10px",
                    },
                },
                status
            ),
        error &&
            h(
                "div",
                {
                    style: {
                        fontSize: "12.5px",
                        color: "#fca5a5",
                        background: "rgba(239,68,68,0.14)",
                        border: "1px solid rgba(248,113,113,0.3)",
                        borderRadius: "8px",
                        padding: "8px 12px",
                        marginBottom: "10px",
                    },
                },
                error
            ),

        h(
            DFL.PanelSection,
            { title: "快捷操作" },
            h(
                DFL.PanelSectionRow,
                null,
                h(
                    DFL.Focusable,
                    {
                        "flow-children": "row",
                        style: { display: "flex", gap: "10px", flexWrap: "wrap", padding: "4px 0" },
                    },
                    h(
                        DFL.DialogButton,
                        {
                            style: { minWidth: "130px" },
                            disabled: busy,
                            onClick: () => void handleScan(),
                        },
                        "扫描下载目录导入"
                    ),
                    h(
                        DFL.DialogButton,
                        {
                            style: { minWidth: "110px" },
                            disabled: busy,
                            onClick: () => void onRefresh(true),
                        },
                        "刷新游戏"
                    ),
                    game.enabled_count > 0 &&
                        h(
                            DFL.DialogButton,
                            {
                                style: { minWidth: "150px" },
                                disabled: busy,
                                onClick: () =>
                                    void onAction(
                                        () => disableAll(game.id),
                                        `已禁用全部 Mod 并恢复「${shortTitle(game.name, 20)}」原版`
                                    ),
                            },
                            "全部禁用（恢复原版）"
                        )
                )
            ),
            h(
                DFL.PanelSectionRow,
                null,
                h(
                    "div",
                    {
                        style: {
                            fontSize: "11.5px",
                            color: "rgba(203,213,225,0.68)",
                            padding: "4px 0",
                            wordBreak: "break-all",
                            lineHeight: "1.5",
                        },
                    },
                    `游戏目录：${game.install_dir}`
                )
            )
        ),

        Array.isArray(inboxFiles) &&
            h(
                DFL.PanelSection,
                { title: `本地待导入文件（${inboxFiles.length}）` },
                inboxFiles.length === 0
                    ? h(
                          DFL.PanelSectionRow,
                          null,
                          h(
                              "div",
                              { style: { fontSize: "12.5px", opacity: 0.7, padding: "6px 0" } },
                              "~/Downloads 与 ~/Mods/Inbox 目录里还没有压缩包或 .pak 文件"
                          )
                      )
                    : inboxFiles.map((f) =>
                          h(
                              DFL.PanelSectionRow,
                              { key: f.path },
                              h(
                                  DFL.ButtonItem,
                                  {
                                      layout: "below",
                                      disabled: busy,
                                      description: `${f.dir} · ${fmtSize(f.size_bytes)}`,
                                      onClick: () =>
                                          void onAction(
                                              () => importLocalFile(game.id, f.path, "auto", true),
                                              `已导入并启用：${f.name}`
                                          ),
                                  },
                                  `导入到当前游戏：${f.name}`
                              )
                          )
                      )
            ),

        h(
            DFL.PanelSection,
            { title: `Mod 列表（${game.enabled_count}/${game.mod_count} 已启用）` },
            game.mods.length === 0
                ? h(
                      DFL.PanelSectionRow,
                      null,
                      h(
                          "div",
                          {
                              style: {
                                  fontSize: "13px",
                                  color: "rgba(203,213,225,0.75)",
                                  background: "rgba(255,255,255,0.035)",
                                  border: "1px dashed rgba(255,255,255,0.14)",
                                  borderRadius: "10px",
                                  padding: "16px",
                                  lineHeight: "1.6",
                              },
                          },
                          "当前游戏还没有 Mod。可在电脑/手机浏览器打开局域网传包页面直接拖入 .zip / .7z / .rar / .pak 压缩包。"
                      )
                  )
                : game.mods.map((mod) => {
                      const conflict =
                          mod.conflicts && mod.conflicts.length
                              ? ` · ⚠与 ${mod.conflicts.join("、")} 存在文件覆盖`
                              : "";
                      return h(
                          "div",
                          {
                              key: mod.id,
                              style: {
                                  background: "rgba(255,255,255,0.04)",
                                  border: mod.enabled
                                      ? "1px solid rgba(56, 189, 248, 0.35)"
                                      : "1px solid rgba(255,255,255,0.08)",
                                  borderRadius: "10px",
                                  padding: "6px 12px 10px",
                                  marginBottom: "8px",
                              },
                          },
                          h(DFL.ToggleField, {
                              label: mod.name,
                              description: `${targetLabelOf(mod.target_id)} · ${mod.file_count} 个文件 · ${fmtSize(
                                  mod.size_bytes
                              )}${conflict}`,
                              checked: !!mod.enabled,
                              disabled: busy,
                              onChange: (val) =>
                                  void onAction(
                                      () => toggleMod(game.id, mod.id, val),
                                      `${val ? "已启用" : "已禁用"}：${mod.name}`
                                  ),
                          }),
                          h(
                              DFL.Focusable,
                              {
                                  "flow-children": "row",
                                  style: { display: "flex", gap: "8px", marginTop: "6px" },
                              },
                              game.targets.length > 1 &&
                                  h(
                                      DFL.DialogButton,
                                      {
                                          style: { maxWidth: "170px", padding: "6px 12px", fontSize: "12px" },
                                          disabled: busy,
                                          onClick: () => {
                                              const idx = game.targets.findIndex(
                                                  (t) => t.id === mod.target_id
                                              );
                                              const nxt = game.targets[(idx + 1) % game.targets.length];
                                              void onAction(
                                                  () => changeModTarget(game.id, mod.id, nxt.id),
                                                  `已切换部署位置：${nxt.label}`
                                              );
                                          },
                                      },
                                      "切换部署位置"
                                  ),
                              h(
                                  DFL.DialogButton,
                                  {
                                      style: { maxWidth: "150px", padding: "6px 12px", fontSize: "12px" },
                                      disabled: busy,
                                      onClick: () => {
                                          if (confirmDeleteId !== mod.id) {
                                              setConfirmDeleteId(mod.id);
                                              return;
                                          }
                                          setConfirmDeleteId("");
                                          void onAction(
                                              () => deleteMod(game.id, mod.id),
                                              `已删除：${mod.name}`
                                          );
                                      },
                                  },
                                  confirmDeleteId === mod.id ? "再次点击确认删除" : "删除 Mod"
                              )
                          )
                      );
                  })
        )
    );
}

function LanPane({ data, busy, status, error, onAction }) {
    return h(
        "div",
        { style: { padding: "6px 8px 32px" } },
        h(
            "div",
            {
                style: {
                    background: "linear-gradient(135deg, rgba(26,159,255,0.18), rgba(15,23,34,0.88))",
                    border: "1px solid rgba(56,189,248,0.32)",
                    borderRadius: "12px",
                    padding: "18px 20px",
                    marginBottom: "14px",
                },
            },
            h(
                "div",
                { style: { fontSize: "18px", fontWeight: 700, color: "#f1f5f9", marginBottom: "6px" } },
                "局域网拖放传包服务"
            ),
            h(
                "div",
                { style: { fontSize: "13px", color: "rgba(226,232,240,0.8)", lineHeight: "1.6" } },
                "在电脑或手机浏览器打开下方地址，选好游戏后把 Nexus 下载的 .zip / .7z / .rar / .pak 直接拖进网页，即可自动传到掌机并同步到 Mod 列表。"
            ),
            h(
                "div",
                {
                    style: {
                        marginTop: "12px",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "8px",
                        padding: "8px 14px",
                        borderRadius: "8px",
                        background: "rgba(0,0,0,0.38)",
                        border: "1px solid rgba(125,211,252,0.3)",
                        color: data?.web_enabled ? "#7dd3fc" : "#94a3b8",
                        fontFamily: "monospace",
                        fontSize: "15px",
                        fontWeight: 700,
                    },
                },
                h("span", {
                    style: {
                        width: "9px",
                        height: "9px",
                        borderRadius: "50%",
                        background: data?.web_enabled ? "#4ade80" : "#64748b",
                    },
                }),
                data?.web_enabled ? data?.web_url || "" : "服务已暂停（下方开关可随时重新开启）"
            )
        ),
        status &&
            h(
                "div",
                { style: { color: "#4ade80", fontSize: "12.5px", marginBottom: "8px" } },
                status
            ),
        error &&
            h(
                "div",
                { style: { color: "#fca5a5", fontSize: "12.5px", marginBottom: "8px" } },
                error
            ),
        h(
            DFL.PanelSection,
            { title: "服务设置" },
            h(
                DFL.PanelSectionRow,
                null,
                h(DFL.ToggleField, {
                    label: "允许局域网设备访问上传页面",
                    description: "关闭后仅保留掌机本机游戏封面显示，外部设备无法连接",
                    checked: !!data?.web_enabled,
                    disabled: busy,
                    onChange: (val) =>
                        void onAction(
                            () => setWebEnabled(val),
                            val ? "局域网传包服务已开启" : "局域网传包服务已暂停"
                        ),
                })
            )
        )
    );
}

function FullManagerPage() {
    const [data, setData] = React.useState(null);
    const [busy, setBusy] = React.useState(false);
    const [status, setStatus] = React.useState("");
    const [error, setError] = React.useState("");

    const refresh = React.useCallback(async (rescan = false) => {
        setError("");
        try {
            const res = await fetchAndEnrichState(rescan);
            if (res && res.ok !== false) setData(res);
            else if (res?.error) setError(res.error);
        } catch (err) {
            setError(err instanceof Error ? err.message : String(err));
        }
    }, []);

    React.useEffect(() => {
        void refresh(true);
    }, [refresh]);

    const runAction = async (fn, okMsg) => {
        if (busy) return;
        setBusy(true);
        setError("");
        setStatus("");
        try {
            const raw = await fn();
            if (raw && raw.ok !== false) {
                if (raw.games) {
                    const { enriched } = enrichGamesLocally(raw.games);
                    setData({ ...raw, games: enriched });
                }
                if (okMsg) setStatus(okMsg);
            } else {
                setError(raw?.error || "操作失败");
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : String(err));
        } finally {
            setBusy(false);
        }
    };

    const rawGames = data?.games || [];
    const games = sharedSelectedGameId
        ? [
              ...rawGames.filter((g) => g.id === sharedSelectedGameId),
              ...rawGames.filter((g) => g.id !== sharedSelectedGameId),
          ]
        : rawGames;
    const localBase = data?.local_url || "http://127.0.0.1:18899";

    const pages = games.map((g, idx) => ({
        title: shortTitle(g.name, 14),
        icon: h(GameIcon, { localBase, game: g, size: 22, radius: 5 }),
        route: `${ROUTE_BASE}/g${idx}`,
        content: h(FullGamePane, {
            game: g,
            localBase,
            busy,
            status,
            error,
            onAction: runAction,
            onRefresh: refresh,
        }),
    }));

    pages.push({
        title: "局域网传包",
        icon: h("span", { style: { fontSize: "16px" } }, "📡"),
        route: `${ROUTE_BASE}/lan`,
        content: h(LanPane, { data, busy, status, error, onAction: runAction }),
    });

    return h(DFL.SidebarNavigation, {
        title: manifest.name,
        showTitle: true,
        pages,
    });
}

const index = () => {
    try {
        api.routerHook.addRoute(ROUTE_BASE, () => h(FullManagerPage, null));
    } catch {}
    return {
        name: manifest.name,
        titleView: h("div", { className: DFL.staticClasses.Title }, manifest.name),
        icon: h("span", null, "\uD83E\uDDE9"),
        content: h(QuickPanel, null),
        onDismount() {
            try {
                api.routerHook.removeRoute(ROUTE_BASE);
            } catch {}
        },
    };
};

export { index as default };
