# GPU Undervolt – odovzdanie na prepis do Rustu (egui, ako WMF Control)

> Tento súbor je kompletný kontext z predošlého chatu. Python verzia **v0.10.3** je funkčná referencia
> a záloha na návrat (rollback). Rust verzia ju má nahradiť s **rovnakým správaním a rovnakými súbormi**.
> Komunikácia s používateľom je **po slovensky**, kód a komentáre môžu byť anglicky alebo slovensky bez diakritiky.

## 0. Čo priložiť do nového chatu
1. `gpu-undervolt-v0.10.3-python-baseline.zip` – celé repo Python verzie (zdroják, testy, assets, docs, CI).
2. `WMF-update-v1.4-features.zip` – druhý projekt používateľa (Rust/egui), z ktorého sa preberá štýl, téma, tray a štruktúra.
3. Tento súbor.

## 1. Cieľ a dôvod
- Python appka (customtkinter/Tk) funguje a vyzerá dobre, ale **pri zmene veľkosti okna trhá** – Tk kreslí CPU, ~60 widgetov sa prekresľuje zvlášť. WMF (egui + wgpu) je plynulý.
- Cieľ: **rovnaká appka v Ruste + eframe/egui (wgpu)**, štýl a palety zhodné s WMF, jedna `.exe` bez Pythonu.
- Dlhodobo: spojenie s WMF (budúca karta **Fans**, spoločná téma). WMF-LCK je fork používateľa: https://github.com/Lacin0o/WMF-LCK
- Repo Python verzie: https://github.com/Lacin0o/gpu-undervolt (zmeny z chatu ešte **nie sú pushnuté** – sú len v zipe).

## 2. Hardvér a prostredie
- MacBook Pro 16" 2019 (A2141), **AMD Radeon Pro 5500M** (Navi 14, 24 CU / 1536 SP, 4/8 GB GDDR6), Intel UHD 630.
- Windows 10/11 cez **Boot Camp**, ovládač **project-falcon** (https://github.com/icywire/project-falcon).
- Niekedy sa bootuje cez **t2-gmux-uefi** (https://github.com/Osaul4ik/t2-gmux-uefi):
  - režim 1 = len Radeon (bežný Boot Camp, momentálne používaný),
  - režim 2 = Intel + Radeon (používateľ ho niekedy volí),
  - režimy 3/4 = len Intel, **Radeon vypnutý – autor varuje, že sa nesmie z Windowsu znova zapnúť** (žiadny reštart zariadenia!).
- Fans riadi Apple SMC (nie GPU). Adaptér 96 W, chladenie spoločné s CPU (i7/i9).
- Rozlíšenie v Boot Campe typicky 1536 × 960 logických px (200 %).

## 3. Princíp
Appka mení **soft PowerPlay tabuľku** v registri, ktorú číta ovládač (to isté ako MorePowerTool *Write SPPT*), a reštartuje GPU zariadenie. **Nič sa nenahráva do BIOS-u.** Zmazanie hodnoty = pôvodný BIOS.

- Kľúč: `HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\NNNN`
  – podkľúč, ktorého `DriverDesc` obsahuje `5500M` (číslo sa môže líšiť podľa režimu t2-gmux).
- Hodnota: `PP_PhmSoftPowerPlayTable` (REG_BINARY), dĺžka **1674 B**.
- V Python kóde sú zabudované dve tabuľky (zlib + base64): `STOCK_B64` (továrenský VBIOS) a `REPO_B64` (odporúčaná project-falcon). **Prevziať bajt po bajte** – testy na nich stoja.

## 4. Overené polia tabuľky (všetko little-endian u16)

| bajt | význam (MPT) | stock | odporúčané | poznámka |
|---|---|---|---|---|
| 238 / 246 / 254 | Maximum Voltage GFX (mV) | 1050 | 810 | všetky tri musia byť rovnaké |
| 494 / 510 | Power Limit GPU (W) | 50 | 45 | obe rovnaké |
| 586 / 588 | SMU Min Voltage GFX / SoC (Q2 = mV×4) | 2800 / 2800 | rovnaké | nemeniť |
| **590** | SMU Max Voltage GFX (Q2) | 3800 = **950 mV** | 3250 = 812,5 mV | „link field“, mení sa s napätím GFX |
| **592** | SMU Max Voltage SoC (Q2) | 4200 = 1050 mV | 3200 = 800 mV | overené v MPT (*Maximum Voltage SoC*) |
| 814 | GFX Minimum clock | 300 | 500 | nemeniť |
| **816** | GFX Maximum clock (MHz) | 1450 | 1400 | overené importom z MPT (1350) |
| 878 | SoC Minimum clock | 304 | 304 | nemeniť |
| **880** | SoC Maximum clock (MHz) | 1267 | 900 | falcon znížil → preto stačí SoC 800 mV |
| 894 / 896 / 898 / **900** | Memory DPM 0–3 (MHz) | 95/496/736/750 | 95/496/736/**736** | 900 = max takt pamäte; nesmie byť < DPM2 (898) |
| 226 / 230 / 234 / 242 / 250 | Overdrive GFX max clock | 1665 | 1665 | strop OC taktu |
| 258 | Overdrive Memory max clock | 950 | 950 | strop OC pamäte |
| 526 / 530 | TDC limit SoC / GFX (A) | 10 / 60 | rovnaké | nemeniť; 60 A ≈ 57–63 W na GFX pri 0,95–1,05 V |
| 194–206, 1166–1180 | Features bity, krivka (Curve) | 0 | falcon zmenil (194/196/204 = 257, 202/206 = 1, 1166–1180) | nemeniť |
| 54, 74, 1030, 1034 | ďalšie polia s 1450/750 | – | nezmenené | význam neznámy |

- MPT ukazuje *Maximum Voltage GFX* = 1050 (polia 238…), ale **reálny továrenský strop GFX je 950 mV** (pole 590). Preto „stock“ napätie v appke = **950**.
- **Vzorec poľa 590** (overený na reálnej karte): napätie zaokrúhlené **na najbližší krok regulátora 6,25 mV**, × 4.
  `link_round(mv) = round_half_up(mv*4 / 25) * 25` → 785→3150, 790→3150, 800→3200, 810→3250, 950→3800, 1050→4200.
  (Pôvodná hypotéza 4·mV+10 bola vyvrátená bodom 800→3200. Pri 790 sa rozhodlo „na najbližší“, nie „nahor“.)
- Kalibrácia: `CALIB_DEFAULT = {785:3150, 790:3150, 800:3200, 810:3250}`. Vzorec sa používa, keď ho potvrdia ≥ 4 body
  a žiadny mu neodporuje (`formula_variants`, `formula_verified`, `link_value`, `next_capture` v Python kóde).
  Ak by sa varianty ceil/round líšili, ponúkajú sa len napätia, kde dávajú rovnakú hodnotu.
- SoC napätie: Q2 = mV×4, krok 25 mV (= 4 kroky VID, bez zaokrúhľovania).

## 5. Rozsahy a farby posuvníkov

| posuvník | rozsah / krok | odporúčané | stock | oranžové (OC) |
|---|---|---|---|---|
| Napätie GFX | 700–1050 mV / 5 mV (cez vzorec) | 810 | **950** | > 950 |
| Power limit | 20–70 W / 1 W | 45 | 50 | > 50 |
| Max takt GFX | 700–1665 MHz / 50 MHz + 1665 | 1400 | 1450 | > 1450 |
| Napätie SoC | 700–1050 mV / 25 mV | 800 | 1050 | nikdy |
| Max takt SoC | 600–1267 MHz / 25 MHz + 900 + 1267 | 900 | 1267 | nikdy |
| Max takt pamäte | 736–950 MHz (736, 750, 760…950 po 10) | 736 | 750 | > 750 |

- **Pravidlo oranžovej (požiadavka používateľa):** riziko/OC len ak je hodnota **nad továrenskou AJ odporúčanou**
  (`is_risky(v, rec, stock) = v > max(rec, stock)`). 50 W a 1450 MHz nie sú OC. Oranžové hodnoty vyžadujú potvrdenie.
- Každý posuvník zobrazuje **min, max, stock (biela čiarka hore), odporúčané (zelený trojuholník dole)**, aktuálnu hodnotu
  veľkým písmom a riadok „±X jednotka oproti stock (±%)“ + pri riziku „⚠ nad továrenské aj odporúčané (riziko)“.
  Rozsah dráhy = povolené hodnoty (min/max presne na krajoch). Popisky min/max sa presúvajú, aby sa neprekrývali.
- Upozornenia pri uplatnení: takt SoC > 900 pri SoC ≤ 800 mV; SoC < 800 mV; akékoľvek OC pamäte
  (test stability nezachytí chyby pamäte).

## 6. Predvoľby (každá nastaví všetkých 6 hodnôt)

| predvoľba | GFX | príkon | takt | SoC | takt SoC | pamäť | stav |
|---|---|---|---|---|---|---|---|
| Výkon | 850 mV | 50 W | 1450 | 800 | 900 | 736 | neoverené (odhad) |
| **Odporúčaný** | **810 mV** | 45 W | 1400 | 800 | 900 | 736 | = odporúčaná tabuľka (bajt po bajte) |
| Úsporný | 730 mV | 30 W | 1000 | 800 | 900 | 736 | overené na karte |
| Tichý | 700 mV | 20 W | 700 | 800 | 900 | 736 | overené na karte |

Overené body používateľa: 1400 MHz @ 800 mV, 1000 MHz @ 730 mV, 700 MHz @ 700 mV (so SoC/pamäťou z falconu).

## 7. Funkcie (všetko treba v Rust verzii)
- **Použiť:** zapíše tabuľku (base + zmeny), reštartuje GPU, čaká na zariadenie, uloží do profilu podľa napájania.
  - **Dočasne (bezpečné)** – predvolene zapnuté: po reštarte GPU vráti do registra odporúčanú tabuľku
    (reboot vždy naštartuje odporúčaný stav). Vypnuté = hodnoty ostanú v registri.
- **Test stability** (3/5/10/20 min): dočasne uplatní, každých 10 s kontroluje TDR, zbiera živé hodnoty,
  vyhodnotí záťaž (≥ 60 % vzoriek s taktom ≥ 85 % cieľa alebo príkonom ≥ 60 % limitu), navrhne ďalšie nižšie napätie;
  pri TDR vráti odporúčané. Tlačidlo sa mení na „Zastaviť test“. História `tests.json` (max 200).
  V režime Intel + Radeon pripomenie benchmark na Radeone („Vysoký výkon“ v Nastavenia → Grafika).
- **Obnoviť odporúčané:** zapíše base tabuľku + reštart GPU.
- **Obnoviť továrenské:** potvrdenie → zmaže `PP_PhmSoftPowerPlayTable` natrvalo + reštart GPU; posuvníky na stock.
  Ak je zapnutý agent, upozorní, že po prihlásení sa profil znova uplatní.
- **Načítať z MPT:** prečíta tabuľku z registra (zapísanú MPT bez reštartu), načíta GFX/PL/takt/SoC/takt SoC/pamäť
  do posuvníkov, uloží kalibračný bod napätia (hláška či sedí so vzorcom), **hneď vráti base do registra**.
  Zmeny v neznámych bajtoch → odmietne a vypíše `offset: stará→nová` (max 10).
- **Priečinok záloh:** otvorí `%USERPROFILE%\gpu_undervolt_backup` v Prieskumníkovi.
- **Profily Sieť / Batéria** (karta vpravo): *Načítať/Uložiť* na riadok s názvom, hodnoty pod ním na celú šírku
  (2 riadky: „810 mV · 45 W · 1400 MHz“, „SoC 800 mV / 900 MHz · mem 736 MHz“). Prepínač **Prepínať podľa napájania**:
  okno prepne profil 5 s po zmene napájania (nie počas testu/práce). *Použiť* ukladá do slotu podľa napájania
  (ak je prepínanie vypnuté, vždy Sieť). Profil bez SoC/pamäte = hodnoty z base.
- **Agent na pozadí** (`--agent`, Plánovač úloh pri prihlásení, oneskorenie 30 s, beží aj na batérii, bez limitu):
  - single-instance mutex `Local\GpuUndervoltAgent`; okno drží `Local\GpuUndervoltGui` – kým je okno otvorené, agent nič nerobí;
  - pri štarte zistí režim grafiky (až 6× po 10 s); `igpu` alebo nezistený → koniec;
  - prvé uplatnenie profilu podľa napájania, potom prepínanie pri zmene zdroja (debounce 5 s, poll 5 s), len ak je `auto`;
  - **ochrana pred pádom:** pred uplatnením `pending.json` (s časom); po `STABLE_SECS = 180` s bez TDR sa zmaže;
    TDR → reštart GPU (v registri je base), `notice.json` = `notice_tdr`, zablokuje sa;
    cudzí `pending.json` z **predošlého behu Windowsu** (čas < boot time) → `notice_crash`, blok;
    z tohto behu a mladší ako 180+120 s → čakať (okno overuje); inak blok;
    zmena verzie ovládača (`DriverVersion` vs `driver.json`) → `notice_drv`, blok.
  - Okno pri štarte zobrazí oznam z `notice.json` a zmaže ho.
  - Uplatnenie z okna tiež zapisuje `pending.json`; potvrdí sa po 180 s bez TDR alebo pri **normálnom zatvorení okna** bez TDR.
- **Kontrola ovládača:** pri zmene `DriverVersion` oznam; úspešné *Použiť* novú verziu prijme.
- **Živé hodnoty** (4 grafy: teplota GPU, takt GFX, príkon, napätie jadra; 120 vzoriek, 1 s):
  1. **AMD ADL** (`atiadlxx.dll`): `ADL2_Main_Control_Create(malloc_cb, 1, &ctx)`, `ADL2_Adapter_NumberOfAdapters_Get`,
     `ADL2_New_QueryPMLogData_Get(ctx, idx, buf)`; `ADLPMLogDataOutput` = `{int size; {int supported; int value} sensors[256]}`
     – **poradie size/sensors sa autodetekuje** (príznaky supported musia byť 0/1). Indexy: 1 gfxclk, 2 memclk, 3 socclk,
     8 temp edge, 19 activity gfx, 21 gfx voltage (mV → V), 23 asic power, 27 hotspot. Pri chybe nový pokus o 10 s.
     (Jednotky ADL na reálnej karte ešte neoverené.)
  2. **HWiNFO** zdieľaná pamäť `Global\HWiNFO_SENS_SM2` (záloha): hlavička `<IIIqIIIIII` (sig 'HWiS' = 0x53695748,
     poll_time, offset/size/count senzorov a hodnôt), senzor: názov na +8 (128 B), hodnota: typ +0, index senzora +4,
     label orig +12, label user +140, unit +268 (16 B), value double +284. Staré dáta > 30 s → zatvoriť a hlásiť
     (free HWiNFO vypína Shared Memory po 12 h). Výber hodnôt podľa priorít názvov (`pick_hwinfo`).
  - Stavové hlášky: zdroj ADL / HWiNFO / nedostupné / stale / žiadny senzor / nespoznané (podrobnosti v log.txt).
- **t2-gmux:** režim z `Get-PnpDevice -Class Display -PresentOnly` (status + názov): Radeon OK → `dgpu` alebo `hybrid`
  (ak aj Intel OK); len Intel OK → `igpu`; inak neznámy. **V `igpu` zamknúť** Použiť, test, obnovenia, prepínanie profilov
  aj agenta; povolené len Načítať z MPT. Kým režim nie je známy (zisťuje sa na pozadí 1–2 s), tlačidlá reštartujúce
  Radeon sú zamknuté. **Reštart GPU** má poistku: `Get-PnpDevice -Class Display -PresentOnly | ? FriendlyName -match '5500M'`;
  neprítomný → exit 2, `Status -ne 'OK'` → exit 3, inak `pnputil /restart-device <InstanceId>`; potom čakať na `OK` (≤ 40 s, +5 s).
- **TDR:** `Get-WinEvent -FilterHashtable @{LogName='System'; Id=4101; StartTime=…}` **filtrované na `Message -match 'amdkm'`**
  (v hybride sa nerátajú pády Intel ovládača).
- **Úloha v Plánovači:** názov `GpuUndervolt`, akcia `<exe> --agent`, trigger AtLogOn pre aktuálneho používateľa
  s `Delay PT30S`, `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -MultipleInstances IgnoreNew`,
  `RunLevel Highest`. (Stará verzia používala `schtasks` s predvolenými podmienkami = nebežala na batérii – pri štarte
  okna sa existujúca úloha prepíše.) Argument `--apply-profile` (stará úloha) = alias `--agent`.
- **Žiadne okná konzoly:** všetky powershell/schtasks volania skryté (`CREATE_NO_WINDOW`).
- **Admin:** appka sa pri štarte znova spustí s `runas`; `.exe` má `--uac-admin`.
- **Tray:** minimalizácia skryje okno do oblasti oznámení; tooltip „GPU Undervolt · 63 °C · 1382 MHz · 39 W“;
  klik / *Otvoriť GPU Undervolt* vráti okno, *Ukončiť* zavrie appku. (WMF má zatváranie do tray – tu len minimalizácia.)
- **Téma a jazyk:** v hlavičke dve farebné bodky (červená, modrá; vybraná s bielym prstencom, hover zvýraznenie)
  a segment **EN / SK**; ukladá sa v `config.json`; jazyk predvolene podľa jazyka Windows (sk/cs → SK).
- **Ikony:** `assets/icon.ico` (modrá), `assets/icon_red.ico` (červená) – okno a tray podľa témy, `.exe` modrá.
  16–32 px = zjednodušený blesk, 40–48 = malý čip, 64+ = čip s pinmi; zdroje SVG v `assets/`.
- **`--demo`:** simulované register, ADL, napájanie, režim (na náhľad bez zásahu do systému).

## 8. Rozloženie okna (1040 × 940)
- **Hlavička:** vľavo „Radeon Pro 5500M“ (bold ~26); vpravo zľava doprava pilulky **„text ●“** (bodka za textom):
  režim grafiky (*Radeon only* zelená / *Intel + Radeon* akcent / *Intel only – Radeon off* oranžová / *detecting…* sivá),
  napájanie (*AC power* zelená / *Battery* oranžová), *admin* (zelená / oranžová *not admin*), bodky témy, **EN | SK**.
- Podtitul: „Odporúčané: 810 mV · 45 W · 1400 MHz | Stock (VBIOS, strop SMU): 950 mV · 50 W · 1450 MHz | Zvolené: …“.
- **Ľavý stĺpec (3/5):** segment záložiek *Jadro GFX* / *SoC a pamäť* (prepnutie bez prestavby rozloženia),
  3 karty posuvníkov na záložku, riadok predvolieb (4 pilulky), poznámka k predvoľbám, text kalibrácie/vzorca.
- **Pravý stĺpec (2/5):** karta *Živé hodnoty* (4 grafy s titulkom vľavo, hodnotou vpravo bold, jemný prechod pod čiarou),
  zdroj hodnôt, karta *Profily*, „Napájanie: sieť/batéria“.
- **Ovládací panel:** prepínač *Dočasne (bezpečné)…*, prepínač *Po prihlásení uplatniť profil a prepínať ho na pozadí*,
  *Dĺžka testu (min)* 3|5|10|20, stav testu (napr. „Test: zostáva 3:12 · max 71 °C“), 6 tlačidiel:
  **Použiť** (akcent) · **Test stability** (tmavý akcent) · Obnoviť odporúčané · Obnoviť továrenské · Načítať z MPT · Priečinok záloh.
- **Log** (monospace, ~110 px) dole.
- Náhľady: `docs/screenshot_core.png`, `screenshot_soc.png`, `screenshot_red.png`, `tray.png` (generátor `docs/mockup/`).

## 9. Paleta (zhodná s WMF `src/theme.rs`)
Spoločný základ: BG `#111317`, CARD `#1a1d23`, CARD2 `#232731`, TRACK `#2e333f`, TXT `#e8eaed`, DIM `#8b93a1`,
AMB/WARN `#fbbf24`, AMB_D `#6b5418`, GOOD `#4ade80`.
- Modrá: ACC `#4cc2ff`, ACC_D `#1f5a78`, SEL `#2a7fb0`, text na akcente `#04141c`, hover `#7fd3ff`, graf teploty `#ff8a65`.
- Červená: ACC `#ff4d4f`, ACC_D `#6e1d22`, SEL `#c42b31`, text na akcente `#ffffff`, hover `#ff7476`, graf teploty `#ff8a65`.
- Oranžová (riziko) a zelená (odporúčané) sú v oboch témach rovnaké.

## 10. Súbory v `%USERPROFILE%\gpu_undervolt_backup` (rovnaké formáty kvôli návratu medzi verziami!)
| súbor | obsah |
|---|---|
| `original.bin` | base (odporúčaná) tabuľka – pri 1. štarte z registra, ak chýba hodnota, z `REPO_B64` |
| `original.reg` | .reg pre Safe Mode s **aktuálnym** kľúčom karty (prepíše sa pri zmene kľúča) |
| `profile.json` | `{"ac": {mv,pl,clk,soc,socclk,mem} \| null, "battery": … \| null, "auto": bool}`; starý formát `{mv,pl,clk}` = ac |
| `calibration.json` | `{"785": 3150, …}` (mV → pole 590) |
| `config.json` | `{"lang": "sk"\|"en", "theme": "blue"\|"red"}` |
| `pending.json` | profil + `"t"` (unix čas) [+ `"slot"`] – nepotvrdené uplatnenie |
| `notice.json` | `{"k": "notice_crash"\|"notice_tdr"\|"notice_drv", "p": {…}, "old", "new"}` |
| `driver.json` | `{"v": "<DriverVersion>"}` |
| `tests.json` | zoznam výsledkov testov (`t, mv, pl, clk, secs, result, n, max_temp, avg_clk, avg_pw, loaded`) |
| `log.txt` | `YYYY-MM-DD HH:MM:SS správa` |
| `measure/…` | výsledky meraní |

**Riadky logu, ktoré parsuje `measure.py` (zachovať formát):**
`apply {mv}/{pl}/{clk} temp={bool} slot={slot} soc={soc} restart=True`, `test {mv}/{pl}/{clk} pass|stop|tdr {secs}s {…}`,
`agent: ac|battery {'mv': …, 'pl': …, 'clk': …} restart OK`, `restore -> odporucane restart=True`,
`factory restore restart=True`, `TDR po uplatneni`, `stock test restart=True` (stará verzia).

## 11. Meranie A/B (ostáva v Pythone)
`measure.py` + `measure_ab.bat`: snapshot stavu, 15 s nečinnosť, 10 s nábeh, 120 s záťaž (1 s vzorky, všetky ADL senzory),
kontroly (napätie max ≤ nastavenie + 25 mV, takt p95 ≤ nastavenie + 25, príkon vs limit / NEDOSIAHNUTÝ), porovnanie, zip.
**Importuje `gpu_undervolt.py`** – ak Python appka zmizne z repa, treba `measure.py` osamostatniť alebo portovať.

## 12. Build a CI (Python verzia)
`requirements.txt`: customtkinter ≥ 5.2.2, pystray ≥ 0.19, pillow ≥ 10. `build_exe.bat` / GitHub Actions (windows-latest):
`python selftest.py` → PyInstaller `--noconsole --onefile --uac-admin --collect-all customtkinter --hidden-import pystray._win32
--icon assets/icon.ico --add-data "assets;assets"`; artefakt `GpuUndervolt-exe`, tag `v*` = Release.
Pre Rust: CI s `cargo test` (jadro) + `cargo build --release` na windows-latest, manifest s requireAdministrator.

## 13. WMF (Rust) – čo prevziať
eframe 0.37 (wgpu, default_fonts), tray-icon 0.26.1, windows-sys 0.61.2, libloading 0.9, serde/serde_json, anyhow.
`src/theme.rs`: palety, `pill()`, `accent_switch()` (bodky), `segmented()`; animácie (`animate_bool`), hover stavy;
zatváranie do tray, `--minimized`, `--demo`. WMF má aj zdieľanú pamäť `Local\WMF_CpuTemp`.
Karta **Fans** (budúcnosť): WMF ostane jediný, kto zapisuje do SMC (inpoutx64, MMIO 0xFE0B0000, F0Tg/F1Tg, FnMd);
GPU Undervolt by bol diaľkové ovládanie cez rozšírenú zdieľanú pamäť (otáčky, teploty, režim) + pomenovanú rúru na príkazy.

## 14. Odporúčaný postup prepisu (fázy, každú testuje používateľ)
1. **Jadro + testy** (bez Windows API): tabuľka, polia, vzorec 590, rozsahy, `is_risky`, predvoľby, import (`capture_point`),
   profily, logika agenta a ochrany pred pádom, vyhodnotenie testu. Portovať všetky testy zo `selftest.py` na tých istých
   dátach (STOCK_B64/REPO_B64). Overiť **bajt po bajte rovnaké výsledky** ako Python.
2. **Appka len na čítanie:** egui rozhranie podľa kap. 8–9, ADL + HWiNFO, režim t2-gmux, napájanie. Žiadny zápis.
3. **Zápis a bezpečnosť:** Použiť, Dočasne, Obnoviť odporúčané/továrenské, Načítať z MPT, test stability, TDR, zámok iGPU.
4. **Zvyšok:** profily, agent + Plánovač úloh (rovnaký názov úlohy – po prechode treba úlohu prepísať na novú exe),
   tray, téma/jazyk, ikony, notice/pending/driver.
5. **Porovnanie s Python verziou**, potom prechod. Python verzia ostáva ako záloha.
- Pred kompiláciou pre Windows: `rustup target add x86_64-pc-windows-msvc` + `cargo check --target …`
  (linkovanie MSVC na Linuxe nejde – plný build v CI alebo u používateľa).

## 15. Dôležité rozhodnutia a preferencie používateľa
- Oranžová len nad továrenskou AJ odporúčanou hodnotou. Stock napätie = 950 (reálny strop SMU).
- Odporúčaný = 810 mV (nie 800). Predvoľby nastavujú aj SoC/pamäť (800/900/736).
- SoC napätie **nie je** viazané na GFX (samostatná vetva; viaže sa skôr na takt SoC).
- Power limit max 70 W (vyššie nemá zmysel kvôli TDC 60 A, chladeniu a adaptéru 96 W). Takt max 1665 (OD limit).
- „Test: továrenské“ bol nahradený „Obnoviť továrenské“ (natrvalo).
- Žiadne blikajúce okná PowerShellu. Plynulé UI (dôvod prepisu). Hlavička ako WMF. Téma bodkami, EN/SK.
- Používateľ testuje na reálnom HW a posiela logy/snímky; build zatiaľ robí lokálne (`build_exe.bat`) – pri Ruste `cargo build`.

## 16. Stav overenia
- **Overené na karte:** import z MPT (takt 1350, SoC napätie), vzorec 590 (4 body, „na najbližší“), pole 592 = SoC,
  tri pracovné body, UI v0.10.3 sa otvára a funguje.
- **Neoverené:** predvoľba Výkon (850 mV), jednotky ADL, meranie A/B (`measure_ab.bat` ešte nespustené),
  test stability na reálnej karte, správanie v režime Intel + Radeon (kto riadi interný displej), OC nad 1450 MHz a pamäte
  (ak MPT zmení aj bajty 54/1030 alebo 74/1034, import ich vypíše).

## 17. Poučenia z chýb v Python verzii (relevantné aj pre Rust)
- Okno sa nesmie „schovať“ pred spustením slučky (customtkinter ho potom už neukázal) – v egui ukázať až po prvom snímku.
- Neprepisovať interné atribúty knižnice (tkinter `_w`).
- Všetko, čo sa dá, testovať automaticky; pre UI aspoň simulácia/kontrola stavu; po každej zmene spustiť testy.
- Nikdy nereštartovať Radeon v režime len-Intel; poistka priamo v príkaze reštartu.
