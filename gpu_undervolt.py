"""
GPU Undervolt / OC v0.10.5 - Radeon Pro 5500M (A2141, Boot Camp, driver project-falcon)

Edits only power-play-table fields verified from register exports:
  GFX voltage (238/246/254 + linked field 590), power limit (494, 510), GFX max clock (816).
v0.5: amber only above factory AND recommended, presets from a real card, stability test (TDR watch),
crash protection for apply-at-login, driver-change check, field-590 formula once >= 4 captured points confirm it
(field 590 = voltage rounded to the 6.25 mV VID step, x4; 800 mV -> 3200 disproved the earlier 4*mV+10 guess).
v0.7: GFX/SoC & memory tabs (SoC voltage, SoC clock, memory DPM3), GFX clock to 1665, min/max marks, presets
      Performance/Recommended/Efficient/Quiet, import from MPT for all fields.
v0.6.4: voltage up to 950 mV = factory SMU GFX cap (field 590; 592 = Max Voltage SoC, checked in MPT).
v0.6: AC/battery profiles + background agent (--agent), t2-gmux-uefi aware (Radeon off in iGPU mode is never touched).
"stock" = factory values from your VBIOS, "recommended" = the working state from project-falcon.
Voltages other than 810/785 mV are only accepted after you capture them from MorePowerTool
(field 590 is not linear in voltage - see README).

Run (as admin):  pip install customtkinter  then  python gpu_undervolt.py
Preview without registry:  python gpu_undervolt.py --demo
EXE: see build_exe.bat / GitHub Actions workflow.
"""
import base64
import ctypes
import datetime
import hashlib
import json
import math
import queue
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from pathlib import Path

DEMO = "--demo" in sys.argv

CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
VALUE = "PP_PhmSoftPowerPlayTable"
TABLE_LEN = 1674
V_OFFS, LINK_OFF = (238, 246, 254), 590
PL_OFFS, CLK_OFF = (494, 510), 816
ALLOWED_OFFS = set(V_OFFS) | {LINK_OFF} | set(PL_OFFS) | {CLK_OFF} | {592, 880, 900}
SOC_OFF = 592    # SMU MaxVoltageSoc (Q2 = mV*4): stock 4200 = 1050 mV, odporucane 3200 = 800 mV (overene v MPT).
                 # 586/588 = Min GFX/SoC 700 mV, 590 = Max GFX. SoC je samostatna vetva (pamat, zbernica, displej).
SOC_MIN, SOC_MAX, SOC_STEP = 700, 1050, 25   # krok 25 mV = presne 4 kroky regulatora 6.25 mV (bez zaokruhlovania)
# takty z MPT (zalozka Frequency), overene porovnanim stock BIOS / odporucany stav:
SOCCLK_OFF = 880   # SoC Maximum (MHz): stock 1267, falcon 900 (preto staci SoC 800 mV)
MEM_OFF = 900      # Memory DPM 3 = max takt pamate (MHz): stock 750, falcon 736; Overdrive limit pamate 950 (bajt 258)
MEM_DPM2_OFF = 898  # Memory DPM 2 (736) - DPM 3 nesmie byt nizsie
SOCCLK_MIN, SOCCLK_MAX = 600, 1267                # nad stock sa nejde (SoC OC nema prinos)
MEM_MAX = 950
MV_LO, MV_HI = 700, 1050           # 950 mV = tovarensky strop GFX pre SMU (pole 590); 955-1050 = OC (oranzova),
                                   # 1050 mV = hranica nastavenia vo VBIOS (MPT Maximum Voltage GFX)
PL_MIN, PL_MAX = 20, 70            # stock 50 W; 51-70 W = OC (oranzova). Pri 1050 mV/1650 MHz odhad ~70 W - viac
                                   # nema ucinok, len odstrani ochranu (chladenie spolocne s CPU, adapter 96 W)
CLK_MIN, CLK_MAX, CLK_STEP = 700, 1665, 50    # stock 1450 MHz; 1500-1665 = OC (oranzova); 1665 = Overdrive limit vo VBIOS
# napatie (mV) -> hodnota pola 590, zachytene z MPT na realnej karte; 790 -> 3150 potvrdilo zaokruhlenie na najblizsi
# krok 6.25 mV, takze vzorec plati hned (vsetky napatia 700-950 mV po 5 mV bez dalsej kalibracie)
CALIB_DEFAULT = {785: 3150, 790: 3150, 800: 3200, 810: 3250}
DIR = Path.home() / "gpu_undervolt_backup"
PROFILE, CALIB_FILE, CONFIG = DIR / "profile.json", DIR / "calibration.json", DIR / "config.json"
PENDING, NOTICE, DRIVER_FILE, TESTS = DIR / "pending.json", DIR / "notice.json", DIR / "driver.json", DIR / "tests.json"
# stav registra: w = otlacok posledneho zapisu appky (zmena mimo appky = napr. MPT), run/rt = tabulka v registri
# pri poslednom uspesnom restarte GPU (s tou ovladac bezi az do restartu PC)
REGSTATE = DIR / "regstate.json"
STABLE_SECS = 180                  # po tolkych s bez padu ovladaca sa profil povazuje za stabilny
VID_Q2, FORMULA_MIN = 25, 4   # pole 590 = napatie zaokruhlene na krok regulatora 6.25 mV, v Q2 (mV*4 -> krok 25)
                              # vzorec plati az ked ho potvrdia >= 4 zachytene body
# predvolby (kluc textu, mV, W, MHz); None = odporucany stav. Body Vykon/Usporny/Tichy su overene na realnej karte.
VERIFIED_SOC_MEM = (800, 900, 736)   # napatie SoC (mV), takt SoC (MHz), takt pamate (MHz) z project-falcon - overene
# predvolby (kluc textu, GFX mV, W, MHz, SoC mV, SoC MHz, pamat MHz): kazda nastavi aj overene SoC a pamat,
# lebo s nimi boli body Odporucany/Usporny/Tichy overene na realnej karte. Odporucany = presne odporucana
# tabulka (810/45/1400, SoC 800/900, pamat 736). Vykon zatial neovereny.
PRESETS = tuple((k, mv, pl, clk) + VERIFIED_SOC_MEM for k, mv, pl, clk in (
    ("pre_perf", 850, 50, 1450), ("pre_rec", 810, 45, 1400), ("pre_eco", 730, 30, 1000), ("pre_quiet", 700, 20, 700)))
TASK = "GpuUndervolt"

STOCK_B64 = "eNrrYuNhYHzE+IqDgWGHFQNDLQMISDPAQSEDMmAEYi4gXsXKwPCZhYHBjgVCg/A7JgjNwgrBWswMOIEO0CADNBzPAKFNGCHyIIwLNAAxHxDLMRAGjWwILMWCSW8DulMEqC5MGIJTgOw8IGZC8jMMpxCJ0f0Kw3uYMGmQepD9ExghWBLINsLhF0lo+BOikQEwZhl2vz+92okN01x0PkivDdj/mQzTGIqhEBX8KQCGBdCd3kAIA0u5lnJ9AMIbfBkCDWARJrgc7wNfuz/3lu0tmaFuDxFvsAeJ8zxVseu5zWH30JXdnpGRBbs4UL1S5yT7vaYbbL6XKuxTN2ywl7V4bgsSN5ZOsT/xntcOpMermtn+1ppddiDxXbei7P/cc7Mr819n/yKL+YDhzENgc6oXxNrv5mews3Q9blvBvQSo74AdE5I7kQEucR3GVawvmHFDA8bPLKh8O5YNSBBdPp7hA+MDpndM6OImjCwo9uhg8LWYFZDgBUbK4CrWzyzvmOxYPgMhCysLqxbQRAYmZqD7fzOC4lWDy4MXBDuEJURB8AsjCIJCBKiOgREYWNGQhMbExBLIYIyScycwYkIuBhMOE44w4XgGBWZGBhyBjQe88Vlok3fguU2x3lGb4uQq2whLkz2Jhy/bEKt/ChCisNkYSAaM4PLHjSQ9pwm4ZSQDADjL0hU="   # tovarenska tabulka z VBIOS (zlib+base64)
REPO_B64 = "eNrrYuNhYHzE+IqDgWGHFQNDLQMISDPAQSEDMmAEYi4gXsXKwPCZhYHBjgVCg/A7JgjNwgrBWswMOIEO0CADNBzPAKFNGCHyIIwLNAAxHxDLgdwEBBC3QRlooJENgUFuQqe3AbEIUF2YMASnANl5QMyE5GcYTiESo/sVhvcwYdIg9SD7JzBCsCSQbYTD35LQ8CdEIwNgzDLsfn96tRPQv7pocuh8kF4bsP8zGaYxFEMhKvhTAApzBgZvIISBpVxLuT4A4SaeBp4GsAgTXI73ga/dn3vL9pbMULeHiDfYg8R5nqrY9dzmsHvoym7PyMiCXRyoXqlzkv1e0w0230sV9qkbNtjLWjy3BYkbS6fYn3jPawfS41XNbH9rzS47kPiuW1H2f+652ZX5r7N/kcV8wHDmIbA51Qti7XfzM9hZuh63reBeAtR3wI4JyZ3IAJf4F8YK1hfMuKEB42cWVL4dywYkaMDYgqI+nuED4wOmB0zo+kwYWVDs0cHgazErIMELjJTBVayfWd4x2bF8BkIWVhZWLaCJDEzMQPf/ZgTFqwaXBy8IdghLiILgF0YQBIUIUB0DIzCwoiEJjYmJJZDBGCUbTmDEhFwMJhwmHGHC8QwKzIxIiQWkMcJyy17NmH5bruvKNrjy/xufhTZ5B57bFOsdtSlOrrKNsDTZk3j4sg0DkWAKEKKw2RhIBozg8seNJD2nCbhlJAMAPr7W2A=="     # overeny funkcny stav z repozitara (zlib+base64)

# ---------------------------------------------------------------- jazyk / language
STR = {
    "sk": {
        "e_len": "Neočakávaná dĺžka tabuľky: {n} B (očakávané {exp}).",
        "e_equal": "Polia, ktoré majú byť rovnaké, sa líšia.",
        "e_vals": "Neočakávané hodnoty v tabuľke: {f}",
        "e_mv": "Napätie {mv} mV nie je kalibrované. Pridaj ho cez „Zachytiť z MPT“.",
        "e_pl": "Power limit: {lo}-{hi} W.",
        "e_clk": "Takt: {lo}-{hi} MHz po {st} MHz.",
        "e_calib": "Tabuľka v registri nesedí s kalibráciou napätia.",
        "e_cap_range": "Napätie mimo {lo}-{hi} mV – zachytenie zrušené.",
        "e_cap_other": "MPT zmenil aj bajty, ktoré appka nepozná ({offs}) – import zrušený. Pošli mi tento riadok.",
        "cap_skip": "Mimo rozsahu appky, nenastavené: {what}.",
        "e_soc": "Napätie SoC: {lo}-{hi} mV po {st} mV.",
        "e_socclk": "Takt SoC: {lo}-{hi} MHz.", "e_mem": "Takt pamäte: {lo}-{hi} MHz.",
        "p_socclk": "Max takt SoC", "p_mem": "Max takt pamäte", "tab_core": "Jadro GFX", "tab_soc": "SoC a pamäť",
        "g_min": "min", "g_max": "max",
        "warn_socclk": "⚠ Takt SoC {socclk} MHz je nad odporúčanými 900 MHz pri napätí SoC {soc} mV – to nie je overené (stock 1267 MHz beží pri 1050 mV). Pri blikaní alebo chybách zvýš napätie SoC.",
        "warn_soclow": "⚠ Napätie SoC {soc} mV je pod odporúčanými 800 mV pri takte SoC {socclk} MHz – over testom stability (prejaví sa skôr blikaním obrazu alebo chybami pamäte).",
        "warn_mem": "⚠ OC pamäte {mem} MHz: sleduj artefakty a blikanie obrazu; test stability odhalí len pád ovládača, nie chyby pamäte. Pri problémoch vráť 736/750 MHz alebo zvýš napätie SoC.", "cap_reg": "Register vrátený na odporúčané (tabuľka z MPT nebola aktívna).",
        "admin_yes": "● správca", "admin_no": "● bez práv správcu",
        "pill_admin": "správca", "pill_noadmin": "bez práv správcu", "pill_ac": "Adaptér", "pill_bat": "Batéria",
        "pill_power_unk": "Napájanie ?", "mode_wait": "● zisťujem grafiku…",
        "sub": "Odporúčané: {rmv} mV · {rpl} W · {rclk} MHz   |   Stock (VBIOS, strop SMU): {smv} mV · {spl} W · {sclk} MHz   |   Vybrané: {mv} mV · {pl} W · {clk} MHz",
        "p_mv": "Napätie GFX", "p_pl": "Power limit", "p_clk": "Max takt GFX", "p_soc": "Napätie SoC",
        "g_stock": "stock", "g_rec": "odporúčané",
        "delta": "{d:+d} {u} oproti stock ({p:+.0f} %)", "oc_tag": "   ⚠ nad továrenské aj odporúčané (riziko)",
        "live": "Živé hodnoty", "l_temp": "Teplota GPU", "l_clk": "Takt GFX", "l_pw": "Príkon", "l_volt": "Napätie jadra",
        "src_adl": "Zdroj: ovládač AMD (ADL) – HWiNFO netreba.",
        "hw_none": "Živé hodnoty nedostupné: ovládač AMD ich neposkytol a HWiNFO nebeží. Spusti HWiNFO64, nechaj otvorené okno Sensors a zapni Settings → Shared Memory Support. Podrobnosti v log.txt.",
        "hw_stale": "HWiNFO beží, ale zdieľaná pamäť sa neaktualizuje – vo free verzii sa vypína po 12 h (znova ju zapni v Settings) alebo je zavreté okno Sensors.",
        "hw_ok": "Zdroj: HWiNFO (názvy senzorov sú v log.txt).",
        "hw_nosens": "HWiNFO beží, ale senzor AMD GPU sa nenašiel (zoznam senzorov je v log.txt).",
        "hw_nomatch": "HWiNFO vidí GPU, ale nespoznal som názvy hodnôt – pošli log.txt.",
        "sw_temp": "Dočasne (bezpečné): po reštarte GPU vrátiť pôvodnú tabuľku do registra",
        "sw_auto": "Po prihlásení uplatniť profil a prepínať ho na pozadí (Plánovač úloh)",
        "prof_title": "Profily", "sw_power": "Prepínať podľa napájania",
        "slot_ac": "🔌 Sieť", "slot_battery": "🔋 Batéria", "slot_empty": "– neuložený –",
        "b_save": "Uložiť", "b_load": "Načítať",
        "slot_saved": "Uložené ako profil {slot}: {mv} mV / {pl} W / {clk} MHz.",
        "slot_none": "Profil {slot} ešte nie je uložený.",
        "power_on": "Prepínanie podľa napájania: zapnuté. Kým je okno otvorené, prepína okno; po zatvorení agent na pozadí (zapni aj uplatnenie po prihlásení).",
        "power_off": "Prepínanie podľa napájania: vypnuté – platí profil pre sieť.",
        "power_need_bat": "Ulož ešte profil pre batériu – dovtedy sa aj na batérii použije profil pre sieť.",
        "pw_now": "Napájanie: {src}", "src_ac": "sieť", "src_battery": "batéria", "src_unk": "neznáme",
        "power_switch": "Napájanie: {src} → uplatňujem profil {slot}.",
        "mode_dgpu": "● iba Radeon", "mode_hybrid": "● Intel + Radeon (t2-gmux)", "mode_igpu": "● iba Intel – Radeon vypnutý",
        "mode_unk": "● grafika nezistená",
        "igpu_lock": "⚠ Radeon je vypnutý (t2-gmux režim iGPU). Appka ho nezapína – Použiť, test, obnovenie a prepínanie profilov sú zablokované. Na ladenie nabootuj bežný režim alebo Intel + Radeon.",
        "hw_igpu": "Radeon je vypnutý (t2-gmux režim iGPU) – živé hodnoty nie sú k dispozícii.",
        "test_hybrid": "Režim Intel + Radeon: benchmark musí bežať na Radeone – v Nastavenia → Systém → Obrazovka → Grafika mu nastav „Vysoký výkon“.",

        "tray_open": "Otvoriť GPU Undervolt", "tray_quit": "Ukončiť",
        "th_blue": "Modrá", "th_red": "Červená", "th_busy": "Tému zmeníš po skončení testu alebo prebiehajúcej zmeny.",
        "tray_none": "Ikona v lište nie je dostupná (chýba knižnica pystray) – okno sa len minimalizuje.",
        "b_apply": "Použiť", "b_restore": "Obnoviť odporúčané", "b_factory": "Obnoviť továrenské",
        "b_folder": "Priečinok záloh", "b_capture": "Načítať z MPT",
        "pre_lbl": "Predvoľby:", "pre_rec": "Odporúčaný", "pre_perf": "Výkon", "pre_eco": "Úsporný", "pre_quiet": "Tichý",
        "pre_note": "Výkon 1450 MHz/850 mV/50 W – neoverený, over testom stability · Odporúčaný 1400/810 · Úsporný 1000/730 · Tichý 700/700 – overené na reálnej karte. Každá predvoľba nastaví aj overené SoC 800 mV / 900 MHz a pamäť 736 MHz.",
        "pre_need": "Predvoľba {name}: {mv} mV ešte nie je kalibrované – zachyť ho cez MPT (takt a power limit sú nastavené).",
        "f_on": "Napätie: pole 590 = napätie zaokrúhlené na {r} krok 6,25 mV, potvrdené na {n} bodoch – dostupné všetky hodnoty po 5 mV.",
        "f_part": "Napätie: vzorec (krok 6,25 mV) potvrdený na {n} bodoch, smer zaokrúhlenia ešte nie je istý – dostupné sú len napätia, kde na ňom nezáleží. Zachyť {next} mV a odomknú sa všetky.",
        "f_off": "Kalibrované napätia: {pts} mV. Na odomknutie rozsahu 700–950 mV chýba ešte bodov: {left} – odporúčam zachytiť {next} mV.",
        "f_bad": "Kalibrované napätia: {pts} mV. Niektorý bod nesedí so vzorcom (krok 6,25 mV) – používajú sa len zachytené hodnoty.",
        "r_ceil": "vyšší", "r_round": "najbližší",
        "cap_f_yes": "✓ sedí so vzorcom (krok 6,25 mV).", "cap_f_no": "✗ nesedí so vzorcom (očakávané {e}).",
        "b_test": "Test stability", "b_test_stop": "Zastaviť test", "test_dur": "Dĺžka testu (min):",
        "test_start": "Test {mv} mV / {pl} W / {clk} MHz beží {m} min. Teraz spusti záťaž (hru alebo benchmark, napr. Unigine Superposition, 3DMark) a nechaj ju bežať.",
        "test_tick": "Test: zostáva {m}:{s:02d}{extra}",
        "test_sum": "max {t} °C · priemer {c} MHz · {p} W",
        "test_pass": "✓ Stabilné: {mv} mV / {pl} W / {clk} MHz počas {m} min ({sum}).",
        "test_next": "Ďalší krok: skús {mv} mV pri rovnakom takte. Hodnoty z testu zostávajú aktívne, „Použiť“ ich uloží ako profil.",
        "test_next_cap": "Nižšie kalibrované napätie nie je – ďalšie zachyť cez MPT.",
        "test_noload": "⚠ GPU nebola počas testu dostatočne zaťažená – výsledok nie je preukazný. Spusti počas testu hru alebo benchmark.",
        "test_unknown": "(záťaž sa nedala overiť – chýbajú živé hodnoty)",
        "test_tdr": "✗ Ovládač spadol (TDR) pri {mv} mV / {clk} MHz – nestabilné. Vrátené odporúčané. Skús vyššie napätie alebo nižší takt.",
        "test_stop": "Test zastavený po {t}. Testované hodnoty zostávajú aktívne do reštartu GPU („Obnoviť odporúčané“ ich vráti).",
        "test_fail": "Test sa nespustil: reštart GPU zlyhal.",
        "pend_ok": "Profil {mv} mV / {pl} W / {clk} MHz beží {m} min bez pádu ovládača – potvrdený pre uplatnenie po prihlásení.",
        "pend_tdr": "⚠ Po uplatnení spadol ovládač (TDR) – vraciam odporúčané. Profil sa po prihlásení neuplatní, kým nedáš Použiť.",
        "notice_crash": "⚠ Profil {p} sa po prihlásení NEUPLATNIL: predošlé uplatnenie nebolo potvrdené ako stabilné (pád systému?). Over hodnoty a daj Použiť.",
        "notice_tdr": "⚠ Profil {p} po prihlásení spôsobil pád ovládača (TDR) a bol vrátený na odporúčané.",
        "notice_drv": "⚠ Profil sa po prihlásení neuplatnil: zmenil sa ovládač ({old} → {new}).",
        "drv_changed": "⚠ Zmenil sa ovládač ({old} → {new}). Zálohy a odporúčané hodnoty sú z pôvodného – over ich. Úspešné „Použiť“ nový ovládač prijme.",
        "help_cap": "Import z MPT: v MPT nastav napätie GFX, power limit alebo max. takt GFX, daj Write SPPT (bez reštartu) a tu stlač „Načítať z MPT“ – hodnoty sa načítajú do posuvníkov a register sa sám vráti na odporúčané.",
        "st_fact": "Stav tabuľky: továrenský – v registri nie je soft tabuľka, platí VBIOS ({v}).",
        "st_rec": "Stav tabuľky: odporúčaná ({v}).",
        "st_custom": "Stav tabuľky: vlastné hodnoty ({v}).",
        "st_ext": "⚠ Tabuľka v registri bola zmenená mimo appky (napr. v MPT). Posuvníky ukazujú jej hodnoty.",
        "st_ext_live": "⚠ Tabuľka v registri sa práve zmenila mimo appky (napr. v MPT): {v}. Posuvníky sú nastavené podľa nej.",
        "st_temp": "Aktívne sú dočasné hodnoty {v} (do reštartu PC); v registri je odporúčaná tabuľka. Posuvníky ukazujú aktívne hodnoty.",
        "st_run": "Ovládač zatiaľ beží s {v}. Tabuľku z registra načíta až po reštarte GPU (Použiť) alebo PC.",
        "st_pend": "Ovládač ju načíta až po reštarte GPU (Použiť) alebo PC – dovtedy beží s predošlými hodnotami.",
        "st_other": "ℹ Tabuľka má zmeny aj mimo polí, ktoré appka ovláda ({offs}). Použiť / Test ich nahradí odporúčaným základom – ak ich chceš zachovať, nastavuj v MPT.",
        "st_near": "ℹ Mimo krokov posuvníkov (ukazuje najbližšiu hodnotu): {what}.",
        "st_bad": "Tabuľku v registri sa nepodarilo prečítať: {e}",
        "k_found": "Kľúč karty: {key}. Zálohy: {dir}", "demo": "   [DEMO – nič sa nezapisuje]",
        "no_admin": "Nespustené ako správca – zápis do registra nepôjde.", "no_gpu": "Karta 5500M sa v registri nenašla.",
        "load_fail": "Načítanie zlyhalo: {e}",
        "working": "… pracujem (obraz môže na pár sekúnd zablikať)",
        "applied": "Použité {mv} mV / {pl} W / {clk} MHz, SoC {soc} mV / {socclk} MHz, pamäť {mem} MHz ({mode}). Reštart GPU: {r}",
        "m_temp": "dočasne", "m_perm": "trvalo", "r_ok": "OK", "r_fail": "ZLYHAL (použi restart64-gpu.exe)",
        "fac_title": "Obnoviť továrenské hodnoty",
        "fac_text": "Zmaže vlastnú PowerPlay tabuľku z registra. Ovládač potom natrvalo (aj po reštarte) použije všetky hodnoty z pôvodného BIOS-u: napätia GFX a SoC, takty GFX, SoC a pamäte aj príkon.\n\nPokračovať?",
        "fac_auto": "Pozor: uplatnenie profilu po prihlásení je zapnuté – pri ďalšom prihlásení sa profil znova uplatní. Ak chceš ostať na továrenských hodnotách, vypni ho.",
        "fac_done": "Obnovené továrenské hodnoty z BIOS-u (vlastná tabuľka zmazaná, platí aj po reštarte). Reštart GPU: {r}",
        "restore_done": "Obnovený odporúčaný stav. Reštart GPU: {r}",
        "auto_on": "Uplatnenie po prihlásení: zapnuté ({r}). Agent sa spustí pri ďalšom prihlásení.", "auto_off": "Uplatnenie po prihlásení: vypnuté ({r})",
        "err": "Chyba: {e}",
        "cap_ok": "Načítané z MPT: {mv} mV / {pl} W / {clk} MHz, SoC {soc} mV / {socclk} MHz, pamäť {mem} MHz (pole 590 = {v}) – nastavené na posuvníkoch. Uplatníš ich tlačidlom Použiť alebo Test stability.",
        "oc_title": "Hodnoty nad továrenské",
        "oc_text": "Zvolil si hodnoty nad továrenské aj odporúčané (OC). Vyššie napätie/takt/príkon zvyšuje teplotu a môže spôsobiť pád ovládača.\n\nDočasný režim chráni pred sivou obrazovkou po reštarte, ale pád počas behu nie.\n\nPokračovať?",
    },
    "en": {
        "e_len": "Unexpected table length: {n} B (expected {exp}).",
        "e_equal": "Fields that should be identical differ.",
        "e_vals": "Unexpected values in table: {f}",
        "e_mv": "Voltage {mv} mV is not calibrated. Add it with \"Capture from MPT\".",
        "e_pl": "Power limit: {lo}-{hi} W.",
        "e_clk": "Clock: {lo}-{hi} MHz in {st} MHz steps.",
        "e_calib": "The registry table does not match the voltage calibration.",
        "e_cap_range": "Voltage outside {lo}-{hi} mV - capture cancelled.",
        "e_cap_other": "MPT also changed bytes the app does not know ({offs}) – import cancelled. Please send me this line.",
        "cap_skip": "Outside the app's range, not set: {what}.",
        "e_soc": "SoC voltage: {lo}-{hi} mV in {st} mV steps.",
        "e_socclk": "SoC clock: {lo}-{hi} MHz.", "e_mem": "Memory clock: {lo}-{hi} MHz.",
        "p_socclk": "SoC max clock", "p_mem": "Memory max clock", "tab_core": "GFX core", "tab_soc": "SoC & memory",
        "g_min": "min", "g_max": "max",
        "warn_socclk": "⚠ SoC clock {socclk} MHz is above the recommended 900 MHz at SoC voltage {soc} mV – not verified (stock 1267 MHz runs at 1050 mV). Raise the SoC voltage if you see flicker or errors.",
        "warn_soclow": "⚠ SoC voltage {soc} mV is below the recommended 800 mV at SoC clock {socclk} MHz – verify with a stability test (problems show as screen flicker or memory errors rather than a crash).",
        "warn_mem": "⚠ Memory OC {mem} MHz: watch for artifacts and flicker; the stability test only catches driver crashes, not memory errors. If in doubt go back to 736/750 MHz or raise the SoC voltage.", "cap_reg": "Registry reset to recommended (the MPT table was not active).",
        "admin_yes": "● admin", "admin_no": "● not admin",
        "pill_admin": "admin", "pill_noadmin": "not admin", "pill_ac": "AC power", "pill_bat": "Battery",
        "pill_power_unk": "Power ?", "mode_wait": "● detecting graphics…",
        "sub": "Recommended: {rmv} mV · {rpl} W · {rclk} MHz   |   Stock (VBIOS, SMU cap): {smv} mV · {spl} W · {sclk} MHz   |   Selected: {mv} mV · {pl} W · {clk} MHz",
        "p_mv": "GFX voltage", "p_pl": "Power limit", "p_clk": "GFX max clock", "p_soc": "SoC voltage",
        "g_stock": "stock", "g_rec": "recommended",
        "delta": "{d:+d} {u} vs stock ({p:+.0f} %)", "oc_tag": "   ⚠ above factory and recommended (risk)",
        "live": "Live values", "l_temp": "GPU temperature", "l_clk": "GFX clock", "l_pw": "Power", "l_volt": "Core voltage",
        "src_adl": "Source: AMD driver (ADL) – no HWiNFO needed.",
        "hw_none": "No live values: the AMD driver did not provide them and HWiNFO is not running. Start HWiNFO64, keep the Sensors window open and enable Settings → Shared Memory Support. Details in log.txt.",
        "hw_stale": "HWiNFO is running but shared memory is not updating – the free version turns it off after 12 h (re-enable it in Settings) or the Sensors window is closed.",
        "hw_ok": "Source: HWiNFO (sensor names are in log.txt).",
        "hw_nosens": "HWiNFO is running but no AMD GPU sensor was found (sensor list is in log.txt).",
        "hw_nomatch": "HWiNFO sees the GPU but the value names were not recognised – send log.txt.",
        "sw_temp": "Temporary (safe): put the original table back into the registry after the GPU restart",
        "sw_auto": "Apply the profile at login and switch it in the background (Task Scheduler)",
        "prof_title": "Profiles", "sw_power": "Switch with power source",
        "slot_ac": "🔌 AC", "slot_battery": "🔋 Battery", "slot_empty": "– not saved –",
        "b_save": "Save", "b_load": "Load",
        "slot_saved": "Saved as the {slot} profile: {mv} mV / {pl} W / {clk} MHz.",
        "slot_none": "The {slot} profile is not saved yet.",
        "power_on": "Switching with power source: on. While this window is open it switches; after closing, the background agent does (also enable apply at login).",
        "power_off": "Switching with power source: off – the AC profile applies.",
        "power_need_bat": "Save a battery profile too – until then the AC profile is used on battery as well.",
        "pw_now": "Power: {src}", "src_ac": "AC", "src_battery": "battery", "src_unk": "unknown",
        "power_switch": "Power: {src} → applying the {slot} profile.",
        "mode_dgpu": "● Radeon only", "mode_hybrid": "● Intel + Radeon (t2-gmux)", "mode_igpu": "● Intel only – Radeon off",
        "mode_unk": "● graphics unknown",
        "igpu_lock": "⚠ The Radeon is powered off (t2-gmux iGPU mode). The app does not power it on – Apply, test, restore and profile switching are locked. Boot the standard or Intel + Radeon mode to tune.",
        "hw_igpu": "The Radeon is powered off (t2-gmux iGPU mode) – no live values.",
        "test_hybrid": "Intel + Radeon mode: the benchmark must run on the Radeon – set it to \"High performance\" in Settings → System → Display → Graphics.",

        "tray_open": "Open GPU Undervolt", "tray_quit": "Quit",
        "th_blue": "Blue", "th_red": "Red", "th_busy": "Change the theme after the test or the running change finishes.",
        "tray_none": "The tray icon is not available (pystray library missing) – the window is only minimized.",
        "b_apply": "Apply", "b_restore": "Restore recommended", "b_factory": "Restore factory",
        "b_folder": "Backup folder", "b_capture": "Import from MPT",
        "pre_lbl": "Presets:", "pre_rec": "Recommended", "pre_perf": "Performance", "pre_eco": "Efficient", "pre_quiet": "Quiet",
        "pre_note": "Performance 1450 MHz/850 mV/50 W – not verified, run a stability test · Recommended 1400/810 · Efficient 1000/730 · Quiet 700/700 – verified on a real card. Every preset also sets the verified SoC 800 mV / 900 MHz and memory 736 MHz.",
        "pre_need": "Preset {name}: {mv} mV is not calibrated yet – capture it from MPT (clock and power limit are set).",
        "f_on": "Voltage: field 590 = voltage rounded to the {r} 6.25 mV step, confirmed by {n} points – every value in 5 mV steps is available.",
        "f_part": "Voltage: formula (6.25 mV step) confirmed by {n} points, rounding direction not certain yet – only voltages where it does not matter are available. Capture {next} mV to unlock all.",
        "f_off": "Calibrated voltages: {pts} mV. Points still missing to unlock 700–950 mV: {left} – capture {next} mV next.",
        "f_bad": "Calibrated voltages: {pts} mV. A point does not match the formula (6.25 mV step) – only captured values are used.",
        "r_ceil": "next", "r_round": "nearest",
        "cap_f_yes": "✓ matches the formula (6.25 mV step).", "cap_f_no": "✗ does not match the formula (expected {e}).",
        "b_test": "Stability test", "b_test_stop": "Stop test", "test_dur": "Test length (min):",
        "test_start": "Testing {mv} mV / {pl} W / {clk} MHz for {m} min. Start a load now (a game or benchmark, e.g. Unigine Superposition, 3DMark) and keep it running.",
        "test_tick": "Test: {m}:{s:02d} left{extra}",
        "test_sum": "max {t} °C · avg {c} MHz · {p} W",
        "test_pass": "✓ Stable: {mv} mV / {pl} W / {clk} MHz for {m} min ({sum}).",
        "test_next": "Next step: try {mv} mV at the same clock. The tested values stay active; \"Apply\" saves them as the profile.",
        "test_next_cap": "No lower calibrated voltage – capture more from MPT.",
        "test_noload": "⚠ The GPU was not loaded enough during the test – the result is not conclusive. Run a game or benchmark during the test.",
        "test_unknown": "(load could not be verified – no live values)",
        "test_tdr": "✗ The driver crashed (TDR) at {mv} mV / {clk} MHz – unstable. Recommended restored. Try a higher voltage or a lower clock.",
        "test_stop": "Test stopped after {t}. The tested values stay active until the GPU restarts (\"Restore recommended\" reverts them).",
        "test_fail": "The test did not start: GPU restart failed.",
        "pend_ok": "Profile {mv} mV / {pl} W / {clk} MHz has run {m} min without a driver crash – confirmed for apply at login.",
        "pend_tdr": "⚠ The driver crashed (TDR) after applying – restoring recommended. The profile will not be applied at login until you press Apply.",
        "notice_crash": "⚠ Profile {p} was NOT applied at login: the previous apply was never confirmed stable (system crash?). Check the values and press Apply.",
        "notice_tdr": "⚠ Profile {p} crashed the driver (TDR) after login and was reverted to recommended.",
        "notice_drv": "⚠ The profile was not applied at login: the driver changed ({old} → {new}).",
        "drv_changed": "⚠ The driver changed ({old} → {new}). Backups and recommended values come from the old one – check them. A successful \"Apply\" accepts the new driver.",
        "help_cap": "Import from MPT: set GFX voltage, power limit or GFX max clock in MPT, click Write SPPT (no restart) and press \"Import from MPT\" here – the values go to the sliders and the registry is reset to recommended automatically.",
        "st_fact": "Table state: factory – no soft table in the registry, the VBIOS applies ({v}).",
        "st_rec": "Table state: recommended ({v}).",
        "st_custom": "Table state: custom values ({v}).",
        "st_ext": "⚠ The registry table was changed outside the app (e.g. in MPT). The sliders show its values.",
        "st_ext_live": "⚠ The registry table just changed outside the app (e.g. in MPT): {v}. The sliders now follow it.",
        "st_temp": "Temporary values {v} are active (until the PC restarts); the registry holds the recommended table. The sliders show the active values.",
        "st_run": "The driver still runs {v}. It loads the registry table only after a GPU restart (Apply) or a PC restart.",
        "st_pend": "The driver loads it only after a GPU restart (Apply) or a PC restart – until then the previous values run.",
        "st_other": "ℹ The table also changes fields the app does not control ({offs}). Apply / Test replace them with the recommended base – to keep them, tune in MPT.",
        "st_near": "ℹ Off the slider steps (showing the nearest value): {what}.",
        "st_bad": "Could not read the registry table: {e}",
        "k_found": "Card key: {key}. Backups: {dir}", "demo": "   [DEMO - nothing is written]",
        "no_admin": "Not running as admin - registry writes will fail.", "no_gpu": "5500M card not found in the registry.",
        "load_fail": "Loading failed: {e}",
        "working": "… working (the screen may flicker for a few seconds)",
        "applied": "Applied {mv} mV / {pl} W / {clk} MHz, SoC {soc} mV / {socclk} MHz, memory {mem} MHz ({mode}). GPU restart: {r}",
        "m_temp": "temporary", "m_perm": "permanent", "r_ok": "OK", "r_fail": "FAILED (use restart64-gpu.exe)",
        "fac_title": "Restore factory values",
        "fac_text": "Deletes the custom PowerPlay table from the registry. The driver then permanently (also after a reboot) uses every value from the original BIOS: GFX and SoC voltage, GFX, SoC and memory clocks and the power limit.\n\nContinue?",
        "fac_auto": "Note: apply at login is on – the profile will be applied again at the next login. Turn it off to stay on factory values.",
        "fac_done": "Factory values from the BIOS restored (custom table deleted, also after a reboot). GPU restart: {r}",
        "restore_done": "Recommended state restored. GPU restart: {r}",
        "auto_on": "Apply at login: enabled ({r}). The agent starts at the next login.", "auto_off": "Apply at login: disabled ({r})",
        "err": "Error: {e}",
        "cap_ok": "Imported from MPT: {mv} mV / {pl} W / {clk} MHz, SoC {soc} mV / {socclk} MHz, memory {mem} MHz (field 590 = {v}) – set on the sliders. Use Apply or Stability test to apply them.",
        "oc_title": "Values above factory",
        "oc_text": "You selected values above both the factory and the recommended ones (OC). Higher voltage/clock/power raises temperature and can crash the driver.\n\nTemporary mode protects against a grey screen after reboot, but not against a crash while running.\n\nContinue?",
    },
}
LANG = "sk"


def tr(k, **kw):
    s = STR.get(LANG, STR["sk"]).get(k) or STR["sk"][k]
    return s.format(**kw) if kw else s


def detect_lang():
    try:
        if sys.platform == "win32":
            import locale
            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "sk" if locale.windows_locale.get(lid, "").lower().startswith(("sk", "cs")) else "en"
    except Exception:
        pass
    return "sk"


THEME = "blue"
_GEOM = {"g": None}   # poloha a velkost okna pri zmene temy (okno sa vytvori znova na tom istom mieste)


def load_config():
    global LANG, THEME
    LANG = detect_lang()
    try:
        c = json.loads(CONFIG.read_text())
        if c.get("lang") in STR:
            LANG = c["lang"]
        if c.get("theme") in THEMES:
            THEME = c["theme"]
    except Exception:
        pass


def save_config():
    DIR.mkdir(exist_ok=True)
    CONFIG.write_text(json.dumps({"lang": LANG, "theme": THEME}))


# ---------------------------------------------------------------- cista logika
def _unpack(s):
    return zlib.decompress(base64.b64decode(s))


def u16(b, o):
    return int.from_bytes(b[o:o + 2], "little")


def put16(b, o, v):
    b[o:o + 2] = int(v).to_bytes(2, "little")


def read_fields(t):
    if len(t) != TABLE_LEN:
        raise ValueError(tr("e_len", n=len(t), exp=TABLE_LEN))
    mv, pl = {u16(t, o) for o in V_OFFS}, {u16(t, o) for o in PL_OFFS}
    if len(mv) != 1 or len(pl) != 1:
        raise ValueError(tr("e_equal"))
    f = {"mv": mv.pop(), "pl": pl.pop(), "clk": u16(t, CLK_OFF)}
    if not (600 <= f["mv"] <= 1200 and 10 <= f["pl"] <= 200 and 300 <= f["clk"] <= 3000):
        raise ValueError(tr("e_vals", f=f))
    return f


STOCK = read_fields(_unpack(STOCK_B64))
# Polia 238/246/254 (MPT "Maximum Voltage GFX") maju vo VBIOS 1050 mV, ale SMU tabulka ma strop GFX 950 mV
# (pole 590 = 3800, Q2). Pole 592 je "Maximum Voltage SoC" (stock 1050, odporucane 800) - overene v MPT.
# Realny tovarensky strop napatia GFX je teda 950 mV; appka ho pouziva ako "stock" pre napatie.
STOCK_SMU_MV = u16(_unpack(STOCK_B64), LINK_OFF) // 4
STOCK_SOC_MV = u16(_unpack(STOCK_B64), SOC_OFF) // 4           # 1050
STOCK_EFF = {**STOCK, "mv": STOCK_SMU_MV, "soc": STOCK_SOC_MV,
             "socclk": u16(_unpack(STOCK_B64), SOCCLK_OFF), "mem": u16(_unpack(STOCK_B64), MEM_OFF)}   # 1267, 750


def read_extra(t):
    """Napatie SoC, takt SoC a max takt pamate z tabulky."""
    return {"soc": read_soc(t), "socclk": u16(t, SOCCLK_OFF), "mem": u16(t, MEM_OFF)}


def read_soc(t):
    v = u16(t, SOC_OFF)
    return v // 4 if v % 4 == 0 else v / 4


def soc_values():
    return list(range(SOC_MIN, SOC_MAX + 1, SOC_STEP))


def socclk_values():
    return sorted(set(range(SOCCLK_MIN, SOCCLK_MAX + 1, 25)) | {900, SOCCLK_MAX})      # ... 900 ... 1250, 1267


def mem_values(base=None):
    """Max takt pamate (DPM 3): od DPM 2 (736) po Overdrive limit 950; vzdy aj 736 a 750."""
    lo = u16(base, MEM_DPM2_OFF) if base else 736
    return sorted(v for v in {lo, 736, 750} | set(range(760, MEM_MAX + 1, 10)) if v >= lo)


def pl_values():
    return list(range(PL_MIN, PL_MAX + 1))


def clk_values():
    return sorted(set(range(CLK_MIN, CLK_MAX + 1, CLK_STEP)) | {CLK_MAX})          # ... 1600, 1650, 1665


def load_calib():
    c = dict(CALIB_DEFAULT)
    try:
        for k, v in json.loads(CALIB_FILE.read_text()).items():
            if MV_LO <= int(k) <= MV_HI and 0 <= int(v) < 65536:
                c[int(k)] = int(v)
    except Exception:
        pass
    return c


def save_calib(c):
    DIR.mkdir(exist_ok=True)
    CALIB_FILE.write_text(json.dumps({str(k): v for k, v in sorted(c.items())}))


def link_ceil(mv):
    """Napatie zaokruhlene NAHOR na krok 6.25 mV, v Q2 (810 -> 812.5 mV -> 3250)."""
    return -(-mv * 4 // VID_Q2) * VID_Q2


def link_round(mv):
    """Napatie zaokruhlene na NAJBLIZSI krok 6.25 mV, v Q2."""
    q, r = divmod(mv * 4, VID_Q2)
    return (q + (1 if 2 * r >= VID_Q2 else 0)) * VID_Q2


LINK_VARIANTS = (("ceil", link_ceil), ("round", link_round))


def formula_variants(calib):
    """Varianty zaokruhlenia, s ktorymi sedia vsetky zachytene body (810/785/800 sedia s oboma)."""
    return [n for n, f in LINK_VARIANTS if all(v == f(m) for m, v in calib.items())]


def link_formula(mv, calib=None):
    """Hodnota pola 590 podla vzorca; None, ak sa mozne varianty pre toto napatie lisia."""
    names = formula_variants(calib) if calib is not None else [n for n, _ in LINK_VARIANTS]
    vals = {f(mv) for n, f in LINK_VARIANTS if n in names}
    return vals.pop() if len(vals) == 1 else None


def formula_expected(mv):
    a, b = link_ceil(mv), link_round(mv)
    return str(a) if a == b else f"{a} / {b}"


def formula_verified(calib):
    """Vzorec sa pouzije len ak ho potvrdi aspon FORMULA_MIN zachytenych bodov a ziadny mu neodporuje."""
    return len(calib) >= FORMULA_MIN and bool(formula_variants(calib))


def next_capture(calib):
    """Napatie, ktorego zachytenie najviac pomoze: rozhodne smer zaokruhlenia (ak este nie je isty)."""
    undecided = len(formula_variants(calib)) == len(LINK_VARIANTS)
    for m in (790, 795, 770, 745, 820, 760, 730):
        if m not in calib and (not undecided or link_ceil(m) != link_round(m)):
            return m
    return None


def mv_values(calib):
    if formula_verified(calib):
        return sorted({m for m in range(MV_LO, MV_HI + 1, 5) if link_formula(m, calib) is not None} | set(calib))
    return sorted(calib)


def link_value(mv, calib):
    if mv in calib:
        return calib[mv]
    if formula_verified(calib) and MV_LO <= mv <= MV_HI and mv % 5 == 0:
        v = link_formula(mv, calib)
        if v is not None:
            return v
    raise ValueError(tr("e_mv", mv=mv))


def is_risky(v, rec, stock):
    """Oranzova / potvrdenie len nad tovarenskou AJ odporucanou hodnotou."""
    return v > max(rec, stock)


def check_targets(mv, pl, clk, calib, soc=None, socclk=None, mem=None):
    link_value(mv, calib)
    if soc is not None and soc not in soc_values():
        raise ValueError(tr("e_soc", lo=SOC_MIN, hi=SOC_MAX, st=SOC_STEP))
    if socclk is not None and socclk not in socclk_values():
        raise ValueError(tr("e_socclk", lo=SOCCLK_MIN, hi=SOCCLK_MAX))
    if mem is not None and mem not in mem_values():
        raise ValueError(tr("e_mem", lo=736, hi=MEM_MAX))
    if pl not in pl_values():
        raise ValueError(tr("e_pl", lo=PL_MIN, hi=PL_MAX))
    if clk not in clk_values():
        raise ValueError(tr("e_clk", lo=CLK_MIN, hi=CLK_MAX, st=CLK_STEP))


def apply_fields(base, mv, pl, clk, calib, soc=None, socclk=None, mem=None):
    """Nova tabulka = base + zmeny; ostatne bajty sa nemenia. None = hodnota z base."""
    check_targets(mv, pl, clk, calib, soc, socclk, mem)
    if mem is not None and mem < u16(base, MEM_DPM2_OFF):
        raise ValueError(tr("e_mem", lo=u16(base, MEM_DPM2_OFF), hi=MEM_MAX))
    cur = read_fields(base)
    try:
        expected = link_value(cur["mv"], calib)
    except ValueError:
        expected = None
    if expected is not None and u16(base, LINK_OFF) != expected:
        raise ValueError(tr("e_calib"))
    new = bytearray(base)
    for o in V_OFFS:
        put16(new, o, mv)
    put16(new, LINK_OFF, link_value(mv, calib))
    for o in PL_OFFS:
        put16(new, o, pl)
    put16(new, CLK_OFF, clk)
    if soc is not None:
        put16(new, SOC_OFF, soc * 4)
    if socclk is not None:
        put16(new, SOCCLK_OFF, socclk)
    if mem is not None:
        put16(new, MEM_OFF, mem)
    return bytes(new)


def capture_point(table, base):
    """Z tabulky zapisanej cez MPT vyberie (napatie, hodnota pola 590, polia {mv, pl, clk}).
    Odmietne zmeny v inych bajtoch a vypise ich (offset stara->nova), aby sa dali doplnit."""
    f = read_fields(table)
    if not MV_LO <= f["mv"] <= MV_HI:
        raise ValueError(tr("e_cap_range", lo=MV_LO, hi=MV_HI))
    other = [o for o in range(0, TABLE_LEN - 1, 2) if table[o:o + 2] != base[o:o + 2] and o not in ALLOWED_OFFS]
    if other:
        offs = ", ".join(f"{o}: {u16(base, o)}→{u16(table, o)}" for o in other[:10]) + (" …" if len(other) > 10 else "")
        raise ValueError(tr("e_cap_other", offs=offs))
    f.update(read_extra(table))
    return f["mv"], u16(table, LINK_OFF), f


def tsha(t):
    """Otlacok tabulky; 'none' = v registri nie je soft tabulka (plati VBIOS)."""
    return "none" if t is None else hashlib.sha256(bytes(t)).hexdigest()[:16]


def table_vals(t):
    """Hodnoty pre posuvniky z tabulky; None = tovarenske (VBIOS). Napatie GFX = strop SMU (pole 590), ak polia
    238/246/254 nesedia so 590 (VBIOS ma v nich 1050 mV, ale realny strop GFX je 950 mV)."""
    if t is None:
        return dict(STOCK_EFF)
    f = {**read_fields(t), **read_extra(t)}
    link = u16(t, LINK_OFF)
    if abs(link - link_round(f["mv"])) > VID_Q2:
        f["mv"] = min(f["mv"], round(link / 4))
    return f


def vals_text(v):
    return (f'{v["mv"]} mV / {v["pl"]} W / {v["clk"]} MHz · SoC {v["soc"]} mV / {v["socclk"]} MHz'
            f' · mem {v["mem"]} MHz')


def other_offsets(t, base):
    """Offsety, v ktorych sa tabulka lisi od zakladu mimo poli, ktore appka nastavuje."""
    if t is None:
        return []
    return [o for o in range(0, TABLE_LEN - 1, 2) if t[o:o + 2] != base[o:o + 2] and o not in ALLOWED_OFFS]


def table_state(reg, base, rs, boot):
    """Stav tabuliek pri starte appky / po navrate do okna.
    reg = tabulka v registri (None = ziadna), base = odporucany zaklad, rs = regstate.json, boot = cas startu PC.
    -> {k: st_fact|st_rec|st_custom, ext: zmenena mimo appky, temp: bezia docasne hodnoty pri odporucanom registri,
        run: hodnoty, s ktorymi ovladac bezi (ak sa lisia od registra), show: hodnoty pre posuvniky, reg: hodnoty
        v registri, other: offsety mimo appky}"""
    rs = rs if isinstance(rs, dict) else {}
    regv = table_vals(reg)
    k = "st_fact" if reg is None else "st_rec" if reg == base else "st_custom"
    ext = "w" in rs and rs["w"] != tsha(reg) and k != "st_rec"
    run = None
    if "run" in rs and float(rs.get("rt", 0)) > boot:      # GPU restartovane v tomto behu Windowsu
        run_t = _unpack(rs["run"]) if rs["run"] else None
        if tsha(run_t) != tsha(reg):
            run = table_vals(run_t)
    temp = run is not None and k == "st_rec" and not ext
    return {"k": k, "ext": ext, "temp": temp, "run": None if temp else run, "show": run if temp else regv,
            "reg": regv, "other": other_offsets(reg, base)}


def note_regstate(**kw):
    """Zaznam do regstate.json; chyba zapisu nesmie zastavit pracu s registrom."""
    try:
        st = read_json(REGSTATE, {})
        st = st if isinstance(st, dict) else {}
        st.update(kw)
        write_json(REGSTATE, st)
    except Exception:  # noqa: BLE001
        pass


def note_running():
    """Po uspesnom restarte GPU: ovladac nacital tabulku, ktora je prave v registri."""
    try:
        key = find_gpu_key()
        if key is None:
            return
        try:
            t = read_table(key)
        except FileNotFoundError:
            t = None
        note_regstate(run=None if t is None else base64.b64encode(zlib.compress(bytes(t), 9)).decode(),
                      rt=time.time())
    except Exception:  # noqa: BLE001
        pass


def evaluate_test(samples, pl, clk):
    """Suhrn testu stability zo zivych hodnot. loaded: True/False, None = neda sa overit (ziadne data)."""
    def stat(k, f):
        v = [x[k] for x in samples if x.get(k) is not None]
        return f(v) if v else None
    s = {"n": len(samples), "max_temp": stat("temp", max), "avg_clk": stat("clk", lambda v: sum(v) / len(v)),
         "avg_pw": stat("pw", lambda v: sum(v) / len(v))}
    busy_ = [x for x in samples if x.get("clk") is not None or x.get("pw") is not None]
    if not busy_:
        s["loaded"] = None
    else:
        hit = sum(1 for x in busy_ if (x.get("clk") or 0) >= 0.85 * clk or (x.get("pw") or 0) >= 0.6 * pl)
        s["loaded"] = hit / len(busy_) >= 0.6
    return s


def next_lower_mv(mv, calib):
    lower = [v for v in mv_values(calib) if v < mv]
    return max(lower) if lower else None


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def write_json(path, data):
    DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(data))


def mark_pending(p, t=None):
    write_json(PENDING, {**p, "t": time.time() if t is None else t})


def clear_pending():
    try:
        PENDING.unlink()
    except FileNotFoundError:
        pass


def add_test_result(rec):
    hist = read_json(TESTS, [])
    hist = (hist if isinstance(hist, list) else [])[-199:] + [rec]
    write_json(TESTS, hist)


def reg_text(key, table):
    return ("Windows Registry Editor Version 5.00\r\n\r\n"
            f"[HKEY_LOCAL_MACHINE\\{CLASS}\\{key}]\r\n"
            f'"{VALUE}"=hex:{",".join(f"{x:02x}" for x in table)}\r\n')


# ---------------------------------------------------------------- Windows (v --demo simulovane)
_demo_reg = {"t": None}


def find_gpu_key():
    if DEMO:
        return "0000"
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLASS) as root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                return None
            i += 1
            if not name.isdigit():
                continue
            try:
                with winreg.OpenKey(root, name) as k:
                    if "5500M" in winreg.QueryValueEx(k, "DriverDesc")[0]:
                        return name
            except OSError:
                continue


def read_table(key):
    if DEMO:
        if _demo_reg["t"] is None:
            raise FileNotFoundError
        return _demo_reg["t"]
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}") as k:
        return bytes(winreg.QueryValueEx(k, VALUE)[0])


def write_table(key, data):
    if DEMO:
        _demo_reg["t"] = bytes(data)
    else:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_BINARY, bytes(data))
    note_regstate(w=tsha(data))


def delete_table(key):
    if DEMO:
        _demo_reg["t"] = None
    else:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}", 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, VALUE)
    note_regstate(w=tsha(None))


# Appka bezi bez konzoly (pythonw / .exe --noconsole): bez CREATE_NO_WINDOW by kazdy prikaz otvoril modre okno
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_hidden(args, **kw):
    """subprocess.run bez okna konzoly (powershell, schtasks)."""
    return subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, **kw)


def ps(cmd):
    r = run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", cmd], text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def restart_gpu():
    if DEMO:
        time.sleep(0.6)
        note_running()
        return True, ""
    # restartuje sa len pritomny Radeon v stave OK - vypnuty Radeon (t2-gmux rezim iGPU) sa nesmie zapnut
    code, out = ps("$d = Get-PnpDevice -Class Display -PresentOnly | Where-Object { $_.FriendlyName -match '5500M' } "
                   "| Select-Object -First 1; if (-not $d) { exit 2 }; if ($d.Status -ne 'OK') { exit 3 }; "
                   "pnputil /restart-device $d.InstanceId")
    if code == 0:
        note_running()
    return code == 0, out


def wait_gpu_ready(timeout=40):
    if DEMO:
        return True
    end = time.time() + timeout
    while time.time() < end:
        _, out = ps("(Get-PnpDevice -Class Display | Where-Object { $_.FriendlyName -match '5500M' }).Status")
        if "OK" in out:
            time.sleep(5)
            return True
        time.sleep(2)
    return False


_demo_tdr = {"n": 0}


def tdr_since(t0):
    """Pocet resetov ovladaca AMD (Event Log System, ID 4101 'Display driver amdkmdag stopped responding')
    od casu t0. Resety ovladaca Intel (hybridny rezim t2-gmux) sa nepocitaju."""
    if DEMO:
        return _demo_tdr["n"]
    secs = int(time.time() - t0) + 5
    _, out = ps("@(Get-WinEvent -FilterHashtable @{LogName='System'; Id=4101; "
                f"StartTime=(Get-Date).AddSeconds(-{secs})}} -ErrorAction SilentlyContinue "
                "| Where-Object { $_.Message -match 'amdkm' }).Count")
    try:
        return int(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0


def driver_version(key):
    if DEMO:
        return "demo"
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}") as k:
            return str(winreg.QueryValueEx(k, "DriverVersion")[0])
    except OSError:
        return None


def driver_change(key):
    """(stara, nova) ak sa ovladac od poslednej potvrdenej verzie zmenil, inak None. Prvu verziu si zapamata."""
    cur = driver_version(key)
    old = (read_json(DRIVER_FILE, {}) or {}).get("v")
    if cur is None:
        return None
    if old is None:
        write_json(DRIVER_FILE, {"v": cur})
        return None
    return (old, cur) if old != cur else None


def accept_driver(key):
    cur = driver_version(key)
    if cur:
        write_json(DRIVER_FILE, {"v": cur})


def load_base(key):
    """Odporucany (overeny) stav. Pri prvom spusteni sa ulozi original.bin + original.reg pre Safe Mode."""
    DIR.mkdir(exist_ok=True)
    orig, regf = DIR / "original.bin", DIR / "original.reg"
    if orig.exists():
        cur = orig.read_bytes()
    else:
        try:
            cur = read_table(key)
        except FileNotFoundError:
            cur = _unpack(REPO_B64)
        read_fields(cur)
        orig.write_bytes(cur)
    # cislo kluca karty sa moze lisit podla rezimu t2-gmux (pribudne Intel) -> .reg vzdy pre aktualny kluc
    reg = b"\xff\xfe" + reg_text(key, cur).encode("utf-16-le")
    if not regf.exists() or regf.read_bytes() != reg:
        regf.write_bytes(reg)
    return cur


def apply_live(key, base, new, temporary):
    """Zapis (alebo zmazanie, ak new is None) -> restart GPU -> (docasne) vratenie zakladnej tabulky."""
    if new is None:
        delete_table(key)
    else:
        write_table(key, new)
    ok, out = False, ""
    try:
        ok, out = restart_gpu()
        if ok:
            wait_gpu_ready()
    finally:
        if temporary:
            write_table(key, base)
    return ok, out


def log(msg):
    DIR.mkdir(exist_ok=True)
    with open(DIR / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def is_admin():
    if DEMO:
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def task_exists():
    if DEMO:
        return _demo_sys["task"]
    return run_hidden(["schtasks", "/Query", "/TN", TASK]).returncode == 0


def autostart(enable):
    """Uloha v Planovaci: agent po prihlaseni. Na rozdiel od schtasks /Create bezi aj na baterii,
    nezastavi sa pri odpojeni adaptera a nema casovy limit (agent bezi celu reliaciu)."""
    if DEMO:
        _demo_sys["task"] = enable
        return True
    if not enable:
        return run_hidden(["schtasks", "/Delete", "/TN", TASK, "/F"], text=True).returncode == 0
    if getattr(sys, "frozen", False):  # zabalene do .exe (PyInstaller)
        exe, args = sys.executable, "--agent"
    else:
        exe = Path(sys.executable)
        exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
        args = f'"{Path(__file__).resolve()}" --agent'
    q = lambda s: "'" + str(s).replace("'", "''") + "'"  # noqa: E731  (PowerShell retazec v apostrofoch)
    user = "($env:USERDOMAIN + '\\' + $env:USERNAME)"
    code, out = ps(f"$a = New-ScheduledTaskAction -Execute {q(exe)} -Argument {q(args)}; "
                   f"$t = New-ScheduledTaskTrigger -AtLogOn -User {user}; $t.Delay = 'PT30S'; "
                   "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
                   "-ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew; "
                   f"$p = New-ScheduledTaskPrincipal -UserId {user} -LogonType Interactive -RunLevel Highest; "
                   f"Register-ScheduledTask -TaskName {TASK} -Action $a -Trigger $t -Settings $s -Principal $p -Force "
                   "| Out-Null")
    if code:
        log(f"autostart: {out}")
    return code == 0


# ---------------------------------------------------------------- profily siet / bateria, rezim grafiky, agent
GUI_MUTEX, AGENT_MUTEX = "Local\\GpuUndervoltGui", "Local\\GpuUndervoltAgent"
SLOTS = ("ac", "battery")
AGENT_POLL, SWITCH_DEBOUNCE = 5, 5     # s
_demo_sys = {"power": "ac", "gui": False, "boot": 0.0, "task": False, "mode": "dgpu"}


def load_profiles():
    """{"ac": {mv,pl,clk}|None, "battery": ...|None, "auto": bool}. Stary profile.json (jeden profil) = siet."""
    d = read_json(PROFILE, {})
    d = d if isinstance(d, dict) else {}
    if "mv" in d:
        d = {"ac": {k: d[k] for k in ("mv", "pl", "clk")}}
    ok = lambda p: p if isinstance(p, dict) and {"mv", "pl", "clk"} <= set(p) else None  # noqa: E731
    return {"ac": ok(d.get("ac")), "battery": ok(d.get("battery")), "auto": bool(d.get("auto", False))}


def save_profiles(pr):
    write_json(PROFILE, {"ac": pr.get("ac"), "battery": pr.get("battery"), "auto": bool(pr.get("auto"))})


def profile_for(pr, src):
    """(slot, profil) pre dany zdroj napajania. Bez auto prepinania alebo bez profilu pre bateriu plati 'siet'."""
    if pr.get("auto") and src == "battery" and pr.get("battery"):
        return "battery", pr["battery"]
    return ("ac", pr["ac"]) if pr.get("ac") else (None, None)


def power_source():
    """'ac' | 'battery' | None (GetSystemPowerStatus)."""
    if DEMO:
        return _demo_sys["power"]

    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = SPS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return None
    return {0: "battery", 1: "ac"}.get(s.ACLineStatus)


def boot_time():
    if DEMO:
        return _demo_sys["boot"]
    k = ctypes.windll.kernel32
    k.GetTickCount64.restype = ctypes.c_ulonglong
    return time.time() - k.GetTickCount64() / 1000


def hold_mutex(name):
    """Vytvori pomenovany mutex (drzi sa do konca procesu). None = uz existuje (iny proces ho drzi)."""
    if DEMO or sys.platform != "win32":
        return "demo"
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    h = k.CreateMutexW(None, 0, name)
    return None if not h or ctypes.get_last_error() == 183 else h   # 183 = ERROR_ALREADY_EXISTS


def gui_running():
    if DEMO:
        return _demo_sys["gui"]
    k = ctypes.windll.kernel32
    k.OpenMutexW.restype = ctypes.c_void_p
    k.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    h = k.OpenMutexW(0x00100000, 0, GUI_MUTEX)   # SYNCHRONIZE
    if h:
        k.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def classify_display(devs):
    """devs = [(status, nazov)] pritomnych grafik -> 'dgpu' | 'hybrid' | 'igpu' | None.
    igpu = t2-gmux rezim 3/4: Radeon je vypnuty a NESMIE sa z Windowsu zapinat (restartovat)."""
    ok = lambda f: any(s.strip().upper() == "OK" and f(n.lower()) for s, n in devs)  # noqa: E731
    amd = ok(lambda n: "5500m" in n or "radeon" in n)
    intel = ok(lambda n: "intel" in n)
    if amd:
        return "hybrid" if intel else "dgpu"
    return "igpu" if intel else None


def display_mode():
    if DEMO:
        return _demo_sys["mode"]
    code, out = ps("Get-PnpDevice -Class Display -PresentOnly | ForEach-Object { [string]$_.Status + '|' + $_.FriendlyName }")
    if code:
        return None
    return classify_display([tuple(x.split("|", 1)) for x in out.splitlines() if "|" in x])


class Agent:
    """Bezi na pozadi po prihlaseni: uplatni profil podla napajania a prepina ho pri zmene siet/bateria.
    Pocas otvoreneho okna appky nerobi nic (prepina okno). Ochrana: pending znacka + kontrola TDR po
    STABLE_SECS; pri pade systemu, TDR, zmene ovladaca alebo rezime iGPU sa zablokuje a zapise oznam."""

    def __init__(self, key, mode):
        self.key, self.mode = key, mode
        self.started = self.blocked = False
        self.t0 = self.last_src = self.cand = None
        self.cand_since = 0.0

    def _block(self, notice, msg):
        self.blocked = True
        if notice:
            write_json(NOTICE, notice)
        log(f"agent: {msg}")

    def _apply(self, slot, p, now):
        base = load_base(self.key)
        new = apply_fields(base, p["mv"], p["pl"], p["clk"], load_calib(), p.get("soc"), p.get("socclk"), p.get("mem"))
        mark_pending({**p, "slot": slot}, t=now)
        ok, _ = apply_live(self.key, base, new, temporary=True)
        log(f"agent: {slot} {p} restart {'OK' if ok else 'FAIL'}")
        if not ok:
            clear_pending()
            return "fail"
        self.t0 = now
        return f"applied:{slot}"

    def _can_apply(self, now):
        """Cudzia pending znacka: z predosleho behu Windowsu = pad, z tohto behu = okno prave overuje."""
        pend = read_json(PENDING)
        if pend:
            t = float(pend.get("t", 0))
            if t >= boot_time() and now - t < STABLE_SECS + 120:
                return "wait"
            self._block({"k": "notice_crash", "p": pend}, f"nepotvrdene uplatnenie {pend}")
            return "crash"
        ch = driver_change(self.key)
        if ch:
            self._block({"k": "notice_drv", "old": ch[0], "new": ch[1]}, f"zmena ovladaca {ch}")
            return "driver"
        return None

    def step(self, now=None):
        now = time.time() if now is None else now
        if self.mode == "igpu":
            return "igpu"
        src = power_source()
        if gui_running():
            if self.started:
                self.last_src, self.cand = src, None
            return "gui"
        if self.t0 is not None:
            if now - self.t0 < STABLE_SECS:
                return "verify"
            t0, self.t0 = self.t0, None
            if tdr_since(t0):
                restart_gpu()                       # v registri je uz zakladna tabulka (docasny rezim)
                self._block({"k": "notice_tdr", "p": (read_json(PENDING) or {})}, "TDR po uplatneni")
                return "tdr"
            clear_pending()
            return "confirmed"
        if self.blocked:
            return "blocked"
        if not self.started:
            why = self._can_apply(now)
            if why:
                return why
            self.started, self.last_src = True, src
            slot, p = profile_for(load_profiles(), src)
            return self._apply(slot, p, now) if p else "noprofile"
        if src is None or src == self.last_src:
            self.cand = None
            return "idle"
        if self.cand != src:
            self.cand, self.cand_since = src, now
            return "debounce"
        if now - self.cand_since < SWITCH_DEBOUNCE:
            return "debounce"
        self.last_src, self.cand = src, None
        pr = load_profiles()
        if not pr["auto"]:
            return "idle"
        why = self._can_apply(now)
        if why:
            return why
        slot, p = profile_for(pr, src)
        return self._apply(slot, p, now) if p else "noprofile"


def run_agent():
    if hold_mutex(AGENT_MUTEX) is None:
        return                                   # agent uz bezi
    key = find_gpu_key()
    if key is None:
        log("agent: karta sa nenasla")
        return
    mode = None
    for _ in range(6):                           # tesne po prihlaseni moze PowerShell/PnP este nebyt pripraveny
        mode = display_mode()
        if mode:
            break
        time.sleep(10)
    log(f"agent: start, rezim grafiky {mode}")
    if mode in ("igpu", None):
        log("agent: Radeon je vypnuty alebo rezim nezisteny - nic sa neuplatni (t2-gmux iGPU)")
        return
    ag, last_err = Agent(key, mode), None
    while True:
        try:
            r = ag.step()
            if r not in ("idle", "gui", "verify", "debounce", "blocked", "wait"):
                log(f"agent: {r}")
        except Exception as e:  # noqa: BLE001
            if str(e) != last_err:
                last_err = str(e)
                log(f"agent chyba: {e}")
        time.sleep(AGENT_POLL)


# ---------------------------------------------------------------- live hodnoty: ovladac AMD (ADL), zaloha HWiNFO
PMLOG_N = 256                                         # ADL_PMLOG_MAX_SENSORS
PMLOG = {"clk": 1, "temp": 8, "volt": 21, "pw": 23}   # GFXCLK, TEMPERATURE_EDGE, GFX_VOLTAGE, ASIC_POWER (ADL_PMLOG_SENSORS)
PMLOG_BUF = 4 + 8 * PMLOG_N + 64


# ADL_PMLOG_SENSORS 1..27 (nazvy pre merania / diagnostiku)
PMLOG_NAMES = {1: "gfxclk", 2: "memclk", 3: "socclk", 4: "uvdclk1", 5: "uvdclk2", 6: "vceclk", 7: "vcnclk",
               8: "temp_edge", 9: "temp_mem", 10: "temp_vrvddc", 11: "temp_vrmvdd", 12: "temp_liquid",
               13: "temp_plx", 14: "fan_rpm", 15: "fan_pct", 16: "soc_voltage", 17: "soc_power", 18: "soc_current",
               19: "activity_gfx", 20: "activity_mem", 21: "gfx_voltage", 22: "mem_voltage", 23: "asic_power",
               24: "temp_vrsoc", 25: "temp_vrmvdd0", 26: "temp_vrmvdd1", 27: "temp_hotspot"}


def parse_pmlog_raw(raw):
    """ADLPMLogDataOutput {int size; {int supported; int value} sensors[256]} -> {index: hodnota} podporovanych.
    Poradie size/sensors sa overi podla priznakov 'supported' (musia byt 0/1). None = nespoznane."""
    for start in (4, 0):
        pairs = [struct.unpack_from("<ii", raw, start + 8 * i) for i in range(PMLOG_N)]
        if all(s in (0, 1) for s, _ in pairs) and any(s for s, _ in pairs):
            return {i: v for i, (s, v) in enumerate(pairs) if s}
    return None


def parse_pmlog(raw):
    """-> {temp, clk, pw, volt} z ADLPMLogDataOutput. None = nespoznane."""
    sens = parse_pmlog_raw(raw)
    if sens is None:
        return None
    out = {k: float(sens[i]) for k, i in PMLOG.items() if i in sens}
    if "volt" in out:
        out["volt"] = out["volt"] / 1000 if out["volt"] > 10 else out["volt"]   # ADL dava mV
    if "temp" in out and not -20 < out["temp"] < 150:
        del out["temp"]
    return out


class Adl:
    """Senzory priamo z ovladaca AMD (atiadlxx.dll) - netreba HWiNFO."""

    RETRY = 10

    def __init__(self):
        self.dll = self.ctx = self.idx = None
        self.next_try, self.err_logged = 0.0, set()
        self.buf = ctypes.create_string_buffer(PMLOG_BUF)

    def _fail(self, msg):
        if msg not in self.err_logged:
            self.err_logged.add(msg)
            log(f"ADL: {msg}")
        self.idx = None
        self.next_try = time.time() + self.RETRY
        return None

    def _query(self, i):
        ctypes.memset(self.buf, 0, PMLOG_BUF)
        r = self.dll.ADL2_New_QueryPMLogData_Get(self.ctx, i, self.buf)
        return parse_pmlog(self.buf.raw) if r >= 0 else None

    def _init(self):
        if self.dll is None:
            try:
                self.dll = ctypes.CDLL("atiadlxx.dll" if struct.calcsize("P") == 8 else "atiadlxy.dll")
                malloc = ctypes.cdll.msvcrt.malloc
                malloc.restype, malloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t]
                cbt = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int)
                self._cb = cbt(lambda n: malloc(n))  # referencia musi zostat nazive
                self.dll.ADL2_Main_Control_Create.argtypes = [cbt, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
                self.dll.ADL2_New_QueryPMLogData_Get.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
                self.dll.ADL2_Adapter_NumberOfAdapters_Get.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
            except (OSError, AttributeError) as e:
                self.dll = None
                return self._fail(f"kniznica/funkcia nedostupna: {e}")
        if self.ctx is None:
            ctx = ctypes.c_void_p()
            r = self.dll.ADL2_Main_Control_Create(self._cb, 1, ctypes.byref(ctx))
            if r < 0:
                return self._fail(f"ADL2_Main_Control_Create = {r}")
            self.ctx = ctx
        n = ctypes.c_int()
        self.dll.ADL2_Adapter_NumberOfAdapters_Get(self.ctx, ctypes.byref(n))
        for i in range(n.value):
            if self._query(i):
                self.idx = i
                log(f"ADL: adapter {i} z {n.value}, PMLog OK")
                return True
        return self._fail(f"ziadny z {n.value} adapterov nevratil PMLog data")

    def read(self):
        if sys.platform != "win32":
            return None
        try:
            if self.idx is None:
                if time.time() < self.next_try or not self._init():
                    return None
            d = self._query(self.idx)
            # po restarte GPU (pnputil) moze byt kontext neplatny -> o chvilu znova inicializovat
            return d if d else self._fail("dotaz zlyhal (restart GPU?)")
        except Exception as e:  # noqa: BLE001
            return self._fail(f"chyba: {e}")


def pick_hwinfo(rows):
    """rows = [(label, unit, value)] senzorov AMD GPU -> {temp, clk, pw, volt} podla priorit nazvov."""
    def first(cond, prefer=()):
        cands = [(l.lower(), v) for l, u, v in rows if cond(l.lower(), u)]
        for p in prefer:
            for l, v in cands:
                if p in l:
                    return v
        return cands[0][1] if cands else None

    no = lambda l, *w: not any(x in l for x in w)  # noqa: E731
    found = {
        "temp": first(lambda l, u: "temp" in l and u.endswith("C") and no(l, "hot", "junction", "mem", "vr", "liquid"),
                      ("gpu temperature", "edge")),
        "clk": first(lambda l, u: "clock" in l and u.lower() == "mhz" and no(l, "mem", "soc", "video", "vclk", "dclk", "fclk"),
                     ("gpu clock", "gfx")),
        "pw": first(lambda l, u: "power" in l and u == "W" and no(l, "limit"), ("asic", "ppt", "total", "gpu power")),
        "volt": first(lambda l, u: "voltage" in l and u == "V" and no(l, "mem", "soc", "vddci", "mvdd"),
                      ("core", "vddc", "gfx")),
    }
    return {k: v for k, v in found.items() if v is not None}


class Hwinfo:
    """HWiNFO Shared Memory (Global\\HWiNFO_SENS_SM2). read() -> (data | None, stavovy kluc)."""
    SIG = 0x53695748  # 'HWiS'
    STALE = 30        # s bez aktualizacie = HWiNFO uz zdielanu pamat neplni (12 h limit free verzie, zavrete Sensors)

    def __init__(self):
        self.h = self.p = None
        self.logged = set()

    def _log_once(self, tag, msg):
        if tag not in self.logged:
            self.logged.add(tag)
            log(msg)

    def _open(self):
        k = ctypes.windll.kernel32
        k.OpenFileMappingW.restype = ctypes.c_void_p
        k.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k.MapViewOfFile.restype = ctypes.c_void_p
        k.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        h = k.OpenFileMappingW(4, 0, "Global\\HWiNFO_SENS_SM2")
        if not h:
            self._log_once("open", f"HWiNFO: OpenFileMapping zlyhalo (GetLastError={k.GetLastError()})")
            return False
        p = k.MapViewOfFile(h, 4, 0, 0, 0)
        if not p:
            k.CloseHandle(ctypes.c_void_p(h))
            return False
        self.h, self.p = h, p
        return True

    def close(self):
        try:
            k = ctypes.windll.kernel32
            if self.p:
                k.UnmapViewOfFile(ctypes.c_void_p(self.p))
            if self.h:
                k.CloseHandle(ctypes.c_void_p(self.h))
        except Exception:
            pass
        self.h = self.p = None

    def read(self):
        if sys.platform != "win32":
            return None, "hw_none"
        try:
            if not self.p and not self._open():
                return None, "hw_none"
            hdr = struct.unpack("<IIIqIIIIII", ctypes.string_at(self.p, 44))
            if hdr[0] != self.SIG:
                self.close()
                return None, "hw_none"
            if abs(time.time() - hdr[3]) > self.STALE:
                self._log_once("stale", f"HWiNFO: data stare {time.time() - hdr[3]:.0f} s")
                self.close()            # drzat stary handle by navzdy ukazovalo zamrznute hodnoty
                return None, "hw_stale"
            _, _, _, _, so, ss, sn, ro, rs, rn = hdr
            buf = ctypes.string_at(self.p, max(so + ss * sn, ro + rs * rn))
            dec = lambda b: b.split(b"\0")[0].decode("cp1252", "replace")  # noqa: E731
            names = [dec(buf[so + i * ss + 8:so + i * ss + 136]) for i in range(sn)]
            self._log_once("names", "HWiNFO senzory: " + " | ".join(names))
            amd = {i for i, n in enumerate(names) if any(s in n.lower() for s in ("radeon", "5500m", "navi"))}
            if not amd:
                return None, "hw_nosens"
            rows = []
            for i in range(rn):
                b = ro + i * rs
                if struct.unpack_from("<I", buf, b + 4)[0] in amd:
                    rows.append((dec(buf[b + 140:b + 268]) or dec(buf[b + 12:b + 140]), dec(buf[b + 268:b + 284]),
                                 struct.unpack_from("<d", buf, b + 284)[0]))
            self._log_once("rows", "HWiNFO hodnoty AMD:\n  " + "\n  ".join(f"{l} [{u}] = {v:.3f}" for l, u, v in rows))
            out = pick_hwinfo(rows)
            return (out, "hw_ok") if out else (None, "hw_nomatch")
        except Exception as e:  # noqa: BLE001
            self._log_once(f"err{e}", f"HWiNFO chyba: {e}")
            self.close()
            return None, "hw_none"


class Live:
    """Najprv ovladac AMD (ADL), ak nedava data, tak HWiNFO. read() -> (data | None, stavovy kluc)."""

    def __init__(self):
        self.adl, self.hw, self.t0 = Adl(), Hwinfo(), time.time()

    def read(self):
        if DEMO:
            t = time.time() - self.t0
            return ({"temp": 62 + 6 * math.sin(t / 7) + 1.5 * math.sin(t * 1.7), "clk": 1330 + 60 * math.sin(t / 3),
                     "pw": 38 + 5 * math.sin(t / 4), "volt": 0.78 + 0.01 * math.sin(t)}, "src_adl")
        d = self.adl.read()
        if d:
            return d, "src_adl"
        return self.hw.read()


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def render_gauge(w, h, bg, segs, ticks, tick_col, stock, rec, knob, ss=3):
    """Obrazok posuvnika s vyhladenymi hranami (Tk Canvas antialiasing nema).
    segs = [(x1, x2, y, farba)] zaoblene pruhy 6 px; ticks = [x]; stock = (x, y, farba); rec = (x, y, farba);
    knob = (x, y, polomer, vypln, obrys). Kreslenie v ss-nasobnom rozliseni a zmensenie = hladke kruhy a hrany."""
    from PIL import Image, ImageDraw
    W, H = max(int(w), 1) * ss, max(int(h), 1) * ss
    im = Image.new("RGB", (W, H), _rgb(bg))
    d = ImageDraw.Draw(im)
    for x1, x2, y, col in segs:
        if x2 > x1:
            d.rounded_rectangle([(x1 - 3) * ss, (y - 3) * ss, (x2 + 3) * ss, (y + 3) * ss], radius=3 * ss, fill=_rgb(col))
    for tx in ticks:
        d.line([(tx * ss, (segs[0][2] - 6) * ss), (tx * ss, (segs[0][2] + 6) * ss)], fill=_rgb(tick_col), width=ss)
    if stock:
        sx, sy, sc = stock
        d.rounded_rectangle([(sx - 1) * ss, (sy - 12) * ss, (sx + 1) * ss, (sy + 12) * ss], radius=ss, fill=_rgb(sc))
    if rec:
        bx, by, bc = rec
        d.polygon([((bx - 5) * ss, (by + 12) * ss), ((bx + 5) * ss, (by + 12) * ss), (bx * ss, (by + 5) * ss)], fill=_rgb(bc))
    kx, ky, r, fill, outline = knob
    d.ellipse([(kx - r - 3) * ss, (ky - r - 3) * ss, (kx + r + 3) * ss, (ky + r + 3) * ss], fill=_rgb(outline))
    d.ellipse([(kx - r) * ss, (ky - r) * ss, (kx + r) * ss, (ky + r) * ss], fill=_rgb(fill))
    return im.resize((max(int(w), 1), max(int(h), 1)), Image.LANCZOS)


def render_spark(w, h, pts, color, bg, ss=3):
    """Graf zivej hodnoty: vyhladena ciara + jemny prechod pod nou. pts = [(x, y)] v pixeloch."""
    from PIL import Image, ImageDraw
    W, H = max(int(w), 1) * ss, max(int(h), 1) * ss
    base = Image.new("RGB", (W, H), _rgb(bg))
    if len(pts) >= 2:
        P = [(x * ss, y * ss) for x, y in pts]
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).polygon(P + [(P[-1][0], H), (P[0][0], H)], fill=255)
        top = min(y for _, y in P)
        col = bytes(int(56 * max(0.0, 1 - (yy - top) / max(H - top, 1))) if yy >= top else 0 for yy in range(H))
        grad = Image.frombytes("L", (1, H), col).resize((W, H))          # 22 % pri ciare -> 0 % dole
        alpha = Image.composite(grad, Image.new("L", (W, H), 0), mask)
        base.paste(Image.new("RGB", (W, H), _rgb(color)), (0, 0), alpha)
        ImageDraw.Draw(base).line(P, fill=_rgb(color), width=2 * ss, joint="curve")
    return base.resize((max(int(w), 1), max(int(h), 1)), Image.LANCZOS)


def render_dot(size, color, bg, ring=None, ss=4):
    """Bodka prepinaca temy (ako WMF): farebny kruh, vybrana ma biely prstenec."""
    from PIL import Image, ImageDraw
    S = size * ss
    im = Image.new("RGB", (S, S), _rgb(bg))
    d = ImageDraw.Draw(im)
    c = S / 2
    if ring:
        d.ellipse([c - 10 * ss, c - 10 * ss, c + 10 * ss, c + 10 * ss], fill=_rgb(ring))
        d.ellipse([c - 8.5 * ss, c - 8.5 * ss, c + 8.5 * ss, c + 8.5 * ss], fill=_rgb(bg))
    d.ellipse([c - 7 * ss, c - 7 * ss, c + 7 * ss, c + 7 * ss], fill=_rgb(color))
    return im.resize((size, size), Image.LANCZOS)


WS_THICKFRAME, WS_MAXIMIZEBOX, GWL_STYLE = 0x00040000, 0x00010000, -16


def frame_style(style):
    """Okno bez tahania okrajov (zmena velkosti v Tk trha), ale s tlacidlom maximalizacie."""
    return (style & ~WS_THICKFRAME) | WS_MAXIMIZEBOX


def fit_size(want, work, scale, title=40):
    """(sirka, vyska) okna v logickych jednotkach tak, aby sa zmestilo na pracovnu plochu (fyzicke px)."""
    ww, wh = work[0] / scale, work[1] / scale - title
    return int(min(want[0], ww)), int(min(want[1], wh))


def lock_window_frame(tk_window):
    """Win32: odoberie WS_THICKFRAME, ponecha WS_MAXIMIZEBOX. True = styl je nastaveny."""
    if sys.platform != "win32" or DEMO:
        return False
    try:
        u = ctypes.windll.user32
        hwnd = u.GetParent(tk_window.winfo_id()) or tk_window.winfo_id()
        get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
        put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
        get.restype, get.argtypes = ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int]
        put.restype, put.argtypes = ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        st = get(hwnd, GWL_STYLE)
        new = frame_style(st)
        if new != st:
            put(hwnd, GWL_STYLE, new)
            u.SetWindowPos(ctypes.c_void_p(hwnd), None, 0, 0, 0, 0, 0x0027)   # NOSIZE|NOMOVE|NOZORDER|FRAMECHANGED
        return True
    except Exception as e:  # noqa: BLE001
        log(f"pevny ram okna: {e}")
        return False


def work_area():
    """Pracovna plocha monitora (bez panela uloh) vo fyzickych px, alebo None."""
    if sys.platform != "win32" or DEMO:
        return None
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
        r = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):   # SPI_GETWORKAREA
            return r.r - r.l, r.b - r.t
    except Exception:  # noqa: BLE001
        pass
    return None


def asset(name):
    """Subor z priecinka assets - pri behu zo zdrojakov aj v zabalenom .exe (PyInstaller --add-data)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "assets" / name


class Tray:
    """Ikona v oblasti oznameni (pystray). Bez kniznice pystray/Pillow je nedostupna - okno sa len minimalizuje.
    Akcie z menu idu do fronty `q` (tkinter nie je thread-safe)."""

    def __init__(self, q, tip, png="icon.png"):
        self.q, self.tip, self.png, self.icon, self.err = q, tip, png, None, None

    def _make(self, open_text, quit_text):
        try:
            import pystray
            from PIL import Image
        except ImportError as e:
            self.err = str(e)
            log(f"tray nedostupny: {e}")
            return None
        img = Image.open(asset(self.png))
        menu = pystray.Menu(pystray.MenuItem(open_text, lambda: self.q.put(("tray_show", None)), default=True),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem(quit_text, lambda: self.q.put(("tray_quit", None))))
        icon = pystray.Icon("GpuUndervolt", img, self.tip, menu)
        threading.Thread(target=icon.run, daemon=True).start()      # run() bez setup = hned viditelna
        return icon

    def show(self, open_text, quit_text):
        """True = ikona je v tray (okno sa moze skryt)."""
        if self.icon is None and self.err is None:
            self.icon = self._make(open_text, quit_text)
            return self.icon is not None
        if self.icon is not None:
            self.icon.visible = True
        return self.icon is not None

    def hide(self):
        if self.icon is not None:
            self.icon.visible = False

    def title(self, text):
        if self.icon is not None and self.icon.title != text:
            self.icon.title = text

    def stop(self):
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------- GUI
# Temy (paleta zhodna s WMF Control): zaklad je rovnaky, meni sa akcent. Oranzova (riziko/OC) a zelena
# (odporucane) su v oboch rovnake, aby varovanie ostalo odlisitelne od akcentu.
THEMES = {
    "blue": dict(BG="#111317", CARD="#1a1d23", CARD2="#232731", TXT="#e8eaed", DIM="#8b93a1", ACC="#4cc2ff",
                 ACC_D="#1f5a78", ACC_T="#04141c", ACC_HOV="#7fd3ff", SEL="#2a7fb0", SP_TEMP="#ff8a65", SP_CLK="#4cc2ff",
                 ICON="icon"),
    "red": dict(BG="#111317", CARD="#1a1d23", CARD2="#232731", TXT="#e8eaed", DIM="#8b93a1", ACC="#ff4d4f",
                ACC_D="#6e1d22", ACC_T="#ffffff", ACC_HOV="#ff7476", SEL="#c42b31", SP_TEMP="#ff8a65", SP_CLK="#ff4d4f",
                ICON="icon_red"),
}
AMB, AMB_D, GOOD, WARN, TRACK = "#fbbf24", "#6b5418", "#4ade80", "#fbbf24", "#2e333f"
FONT = "Segoe UI"


def apply_theme(name):
    """Nastavi globalne farby (BG, CARD, ACC, ...) podla temy; widgety sa vytvaraju az potom."""
    g_ = globals()
    for k, v in THEMES.get(name, THEMES["blue"]).items():
        g_[k] = v


THEME_KEYS = ("BG", "CARD", "CARD2", "TXT", "DIM", "ACC", "ACC_D", "ACC_T", "ACC_HOV", "SEL", "SP_TEMP", "SP_CLK", "ICON")
assert all(set(t) == set(THEME_KEYS) for t in THEMES.values())
BG, CARD, CARD2, TXT, DIM, ACC, ACC_D, ACC_T, ACC_HOV, SEL, SP_TEMP, SP_CLK, ICON = (THEMES["blue"][k] for k in THEME_KEYS)


def run_gui():
    import tkinter as tk
    from tkinter import messagebox
    import customtkinter as ctk

    load_config()
    apply_theme(THEME)
    restart = {"yes": False}

    try:
        from PIL import ImageTk
        pil_ok = True
    except Exception:  # noqa: BLE001
        ImageTk, pil_ok = None, False

    class Gauge(tk.Canvas):
        """Posuvnik: povolene hodnoty (znacky), stock z VBIOS, odporucana hodnota a aktualna volba.
        Drah + gulicka su vyhladeny obrazok (Pillow); pri tahani sa prekresli len obrazok a viac udalosti
        sa zluci do jedneho prekreslenia (after_idle). Texty (stock/odporucane/min/max) sa kreslia len pri zmene
        velkosti alebo jazyka."""

        def __init__(self, master, get_vals, rec, stock):
            super().__init__(master, height=60, bg=CARD, highlightthickness=0, cursor="hand2")
            self.get_vals, self.rec, self.stock = get_vals, rec, stock
            self.warn = max(rec, stock)   # nad touto hodnotou je riziko (oranzova)
            self.value, self.on_change = rec, None
            self.hot = self.drag = self._pending = False
            self._photo = self._img = None
            self._cw, self._resizing, self._settle, self._full_pending = 0, False, None, False
            self.bind("<Configure>", self._on_configure)
            self.bind("<Button-1>", self._press)
            self.bind("<B1-Motion>", self._mouse)
            self.bind("<ButtonRelease-1>", self._release)
            self.bind("<Enter>", lambda e: self._hover(True))
            self.bind("<Leave>", lambda e: self._hover(False))

        def _span(self):
            return max(self.winfo_width(), 60) - 36

        @property
        def lo(self):   # rozsah drahy = povolene hodnoty (+ znacky stock/odporucane), aby min/max boli na krajoch
            return min(min(self.get_vals()), self.rec, self.stock)

        @property
        def hi(self):
            return max(max(self.get_vals()), self.rec, self.stock)

        def x(self, v):
            lo, hi = self.lo, self.hi
            return 18 + (v - lo) / max(hi - lo, 1) * self._span()

        def _on_configure(self, e):
            """Zmena velkosti okna: pocas tahania rychle kreslenie (bez supersamplingu), plna kvalita az po
            dotiahnuti. Viac udalosti v jednom cykle sa zluci do jedneho prekreslenia."""
            if e.width == self._cw:
                return
            first = self._cw == 0
            self._cw = e.width
            if not first:
                self._resizing = True
                if self._settle is not None:
                    self.after_cancel(self._settle)
                self._settle = self.after(150, self._settled)
            if not self._full_pending:
                self._full_pending = True
                self.after_idle(self._full)

        def _full(self):
            self._full_pending = False
            self.draw()

        def _settled(self):
            self._settle, self._resizing = None, False
            self.draw()

        def _press(self, e):
            self.drag = True
            self._mouse(e)

        def _release(self, e):
            self.drag = False
            self.redraw()

        def _hover(self, on):
            self.hot = on
            self.redraw()

        def _mouse(self, e):
            lo, hi = self.lo, self.hi
            v = lo + (e.x - 18) / self._span() * (hi - lo)
            self.set(min(self.get_vals(), key=lambda a: abs(a - v)), True)

        def set(self, v, notify=False):
            changed = v != self.value
            self.value = v
            self.redraw()
            if notify and changed and self.on_change:
                self.on_change()

        def redraw(self):
            """Zlucene prekreslenie: rychle tahanie = jedno prekreslenie za cyklus udalosti."""
            if not self._pending:
                self._pending = True
                self.after_idle(self._render)

        def _render(self):
            self._pending = False
            if not pil_ok:
                self._draw_plain()
                return
            vals, y, w = sorted(self.get_vals()), 32, max(self.winfo_width(), 60)
            lo_v, hi_v = vals[0], vals[-1]
            oc = self.value > self.warn
            segs = [(self.x(self.lo), self.x(self.hi), y, TRACK),
                    (self.x(lo_v), self.x(min(self.warn, hi_v)), y, ACC_D)]
            if hi_v > self.warn:
                segs.append((self.x(self.warn), self.x(hi_v), y, AMB_D))
            segs.append((self.x(self.lo), self.x(self.value), y, AMB if oc else ACC))
            r = 11 if (self.hot or self.drag) else 9
            img = render_gauge(w, 60, CARD, segs, [self.x(a) for a in vals] if len(vals) <= 40 else [], DIM,
                               (self.x(self.stock), y, TXT), (self.x(self.rec), y, GOOD),
                               (self.x(self.value), y, r, AMB if oc else ACC, BG), ss=1 if self._resizing else 3)
            self._photo = ImageTk.PhotoImage(img, master=self)
            if self._img is None:
                self._img = self.create_image(0, 0, image=self._photo, anchor="nw")
                self.tag_lower(self._img)
            else:
                self.itemconfig(self._img, image=self._photo)

        def _texts(self):
            self.delete("txt")
            vals, y, w = sorted(self.get_vals()), 32, self.winfo_width()
            lo_v, hi_v = vals[0], vals[-1]
            side = lambda xx, base: base + ("w" if xx < 60 else "e" if xx > w - 60 else "")  # noqa: E731
            xl, xh, sx, bx = self.x(lo_v), self.x(hi_v), self.x(self.stock), self.x(self.rec)
            self.create_text(sx, y - 20, text=f"{tr('g_stock')} {self.stock}", fill=TXT, font=(FONT, 9),
                             anchor=side(sx, "s"), tags="txt")
            self.create_text(bx, y + 14, text=f"{tr('g_rec')} {self.rec}", fill=GOOD, font=(FONT, 9),
                             anchor=side(bx, "n"), tags="txt")
            # min / max na krajoch: dole, ak tam nie je popis "odporucane", inak hore, ak tam nie je "stock"
            for xe, val, anc in ((xl, f"{tr('g_min')} {lo_v}", "w"), (xh, f"{tr('g_max')} {hi_v}", "e")):
                if abs(bx - xe) > 95:
                    self.create_text(xe, y + 14, text=val, fill=DIM, font=(FONT, 9), anchor="n" + anc, tags="txt")
                elif abs(sx - xe) > 95:
                    self.create_text(xe, y - 20, text=val, fill=DIM, font=(FONT, 9), anchor="s" + anc, tags="txt")

        def draw(self):
            """Uplne prekreslenie (zmena velkosti, jazyka)."""
            if not pil_ok:
                self._draw_plain()
                return
            self._render()
            self._texts()

        def _draw_plain(self):
            """Zalozne kreslenie bez Pillow (Tk Canvas, bez vyhladzovania)."""
            self.delete("all")
            self._img = None
            vals, y = sorted(self.get_vals()), 32
            self.create_line(self.x(self.lo), y, self.x(self.hi), y, fill=TRACK, width=6, capstyle="round")
            lo_v, hi_v = vals[0], vals[-1]
            self.create_line(self.x(lo_v), y, self.x(min(self.warn, hi_v)), y, fill=ACC_D, width=6, capstyle="round")
            if hi_v > self.warn:
                self.create_line(self.x(self.warn), y, self.x(hi_v), y, fill=AMB_D, width=6, capstyle="round")
            if len(vals) <= 40:
                for a in vals:
                    self.create_line(self.x(a), y - 6, self.x(a), y + 6, fill=DIM, width=1)
            oc = self.value > self.warn
            self.create_line(self.x(self.lo), y, self.x(self.value), y, fill=AMB if oc else ACC, width=6, capstyle="round")
            sx, bx = self.x(self.stock), self.x(self.rec)
            self.create_line(sx, y - 12, sx, y + 12, fill=TXT, width=2)
            self.create_polygon(bx - 5, y + 12, bx + 5, y + 12, bx, y + 5, fill=GOOD, outline="")
            self._texts()
            vx, r = self.x(self.value), 11 if (self.hot or self.drag) else 9
            self.create_oval(vx - r, y - r, vx + r, y + r, fill=AMB if oc else ACC, outline=BG, width=3)

    class Spark(tk.Canvas):
        def __init__(self, master, color, fmt="{:.0f}"):
            super().__init__(master, height=72, bg=CARD, highlightthickness=0)
            self.title_key, self.unit, self.color, self.fmt = "", "", color, fmt
            self.vals = deque(maxlen=120)
            self._photo = None
            self._cw, self._resizing, self._settle, self._full_pending = 0, False, None, False
            self.bind("<Configure>", self._on_configure)

        def _on_configure(self, e):
            if e.width == self._cw:
                return
            first = self._cw == 0
            self._cw = e.width
            if not first:
                self._resizing = True
                if self._settle is not None:
                    self.after_cancel(self._settle)
                self._settle = self.after(150, self._settled)
            if not self._full_pending:
                self._full_pending = True
                self.after_idle(self._full)

        def _full(self):
            self._full_pending = False
            self.draw()

        def _settled(self):
            self._settle, self._resizing = None, False
            self.draw()

        def push(self, v):
            if v is not None:
                self.vals.append(v)
            self.draw()

        def draw(self):
            self.delete("all")
            w, h = max(self.winfo_width(), 80), 72
            pts = []
            if self.vals:
                lo, hi = min(self.vals), max(self.vals)
                if hi - lo < 1e-6:
                    lo, hi = lo - 1, hi + 1
                n = len(self.vals)
                pts = [(6 + i * (w - 12) / max(n - 1, 1), h - 6 - (v - lo) / (hi - lo) * (h - 34))
                       for i, v in enumerate(self.vals)]
            if pil_ok:
                self._photo = ImageTk.PhotoImage(render_spark(w, h, pts, self.color, CARD, ss=1 if self._resizing else 3),
                                                 master=self)
                self.create_image(0, 0, image=self._photo, anchor="nw")
            elif len(pts) >= 2:
                self.create_line(*[c for p_ in pts for c in p_], fill=self.color, width=2, smooth=True)
            self.create_text(4, 4, text=tr(self.title_key), fill=DIM, font=(FONT, 10), anchor="nw")
            val = f"{self.fmt.format(self.vals[-1])} {self.unit}" if self.vals else "–"
            self.create_text(w - 4, 2, text=val, fill=TXT if self.vals else DIM, font=(FONT, 16, "bold"), anchor="ne")

    key = find_gpu_key()
    gui_lock = hold_mutex(GUI_MUTEX)   # noqa: F841  agent na pozadi pocas otvoreneho okna nic nerobi
    q, live = queue.Queue(), Live()
    # rezim grafiky (t2-gmux) zistuje PowerShell 1-2 s -> na pozadi; kym nie je znamy, tlacidla co restartuju
    # Radeon su zamknute (rezim 3/4 = Radeon vypnuty, nesmie sa zapinat)
    mode_st = {"m": None, "known": key is None}

    def gpu_locked():
        return not mode_st["known"] or mode_st["m"] == "igpu"

    if key is not None:
        threading.Thread(target=lambda: q.put(("mode", display_mode())), daemon=True).start()
    calib = load_calib()
    ctk.set_appearance_mode("dark")
    if sys.platform == "win32" and not DEMO:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lacin0o.GpuUndervolt")
        except Exception:  # noqa: BLE001
            pass
    app = ctk.CTk(fg_color=BG)
    # Okno je pocas skladania priehladne a zobrazi sa az hotove. NIE withdraw(): customtkinter si withdraw()
    # pred mainloop zapamata a pri nastaveni tmaveho titulku na Windowse okno uz nikdy neukaze.
    try:
        app.attributes("-alpha", 0.0)
    except Exception:  # noqa: BLE001
        pass
    app.title("GPU Undervolt")

    def set_icon():
        try:
            app.iconbitmap(str(asset(ICON + ".ico")))
        except Exception as e:  # noqa: BLE001
            log(f"ikona okna: {e}")
    set_icon()
    app.after(300, set_icon)        # customtkinter po ~200 ms nastavuje vlastnu ikonu
    app.geometry(_GEOM.get("g") or "1040x940")
    app.minsize(1000, 900)
    wa = work_area()
    if wa and not _GEOM.get("g"):
        try:
            sc = app._get_window_scaling()
        except Exception:  # noqa: BLE001
            sc = 1.0
        fw, fh = fit_size((1040, 940), wa, sc)
        if (fw, fh) != (1040, 940):          # okno sa nezmesti -> zmensit (okraje sa tahat neda)
            app.minsize(min(1000, fw), min(900, fh))
            app.geometry(f"{fw}x{fh}")
            log(f"okno zmensene na pracovnu plochu: {fw}x{fh}")
    texts = []  # funkcie, ktore po zmene jazyka znova nastavia texty

    def retext():
        for f in texts:
            f()

    # --- hlavicka
    head = ctk.CTkFrame(app, fg_color="transparent")
    head.pack(fill="x", padx=22, pady=(18, 6))
    ctk.CTkLabel(head, text="Radeon Pro 5500M", font=(FONT, 26, "bold"), text_color=TXT).pack(side="left")

    def on_lang(v):
        global LANG
        LANG = v.lower()
        save_config()
        retext()

    seg = ctk.CTkSegmentedButton(head, values=["EN", "SK"], command=on_lang, width=96, height=30, corner_radius=10,
                                 fg_color=CARD2, selected_color=SEL, selected_hover_color=SEL, text_color=TXT,
                                 unselected_color=CARD2, unselected_hover_color=TRACK, font=(FONT, 13))
    seg.set(LANG.upper())
    seg.pack(side="right", padx=(8, 0))

    def on_theme(new):
        """Zmena temy: ulozi sa a okno sa vytvori znova na tom istom mieste (farby sa nastavuju pri vytvoreni)."""
        global THEME
        if new == THEME:
            return
        if state["busy"] or test["run"]:
            say(tr("th_busy"))
            return
        THEME = new
        save_config()
        _GEOM["g"] = app.geometry()
        restart["yes"] = True
        on_close()

    # prepinac temy ako vo WMF: dve farebne bodky, vybrana s bielym prstencom
    dots_fr = ctk.CTkFrame(head, fg_color=CARD2, corner_radius=10)
    dots_fr.pack(side="right", padx=(8, 0))
    dots = {}

    def draw_dots(hover=None):
        for th, c in dots.items():
            ring = "#ffffff" if th == THEME else TRACK if th == hover else None
            c.delete("all")
            if pil_ok:
                c.img = ImageTk.PhotoImage(render_dot(24, THEMES[th]["ACC"], CARD2, ring), master=c)
                c.create_image(0, 0, image=c.img, anchor="nw")
            else:
                if ring:
                    c.create_oval(2, 2, 22, 22, fill=ring, outline="")
                    c.create_oval(3.5, 3.5, 20.5, 20.5, fill=CARD2, outline="")
                c.create_oval(5, 5, 19, 19, fill=THEMES[th]["ACC"], outline="")

    for th in ("red", "blue"):
        c = tk.Canvas(dots_fr, width=24, height=24, bg=CARD2, highlightthickness=0, cursor="hand2")
        c.pack(side="left", padx=(6 if th == "red" else 2, 6 if th == "blue" else 2), pady=4)
        c.bind("<Button-1>", lambda e, t_=th: on_theme(t_))
        c.bind("<Enter>", lambda e, t_=th: draw_dots(t_))
        c.bind("<Leave>", lambda e: draw_dots())
        dots[th] = c
    draw_dots()

    def make_pill():
        """Pilulka ako vo WMF: text a farebna bodka za nim."""
        fr = ctk.CTkFrame(head, fg_color=CARD, corner_radius=12)
        fr.pack(side="right", padx=(8, 0))
        lb = ctk.CTkLabel(fr, text="", font=(FONT, 13), text_color=TXT, height=26)
        lb.pack(side="left", padx=(12, 5))
        dt = ctk.CTkLabel(fr, text="●", font=(FONT, 11), text_color=GOOD, height=26)
        dt.pack(side="left", padx=(0, 11))
        return lb, dt

    adm_lb, adm_dt = make_pill()
    texts.append(lambda: (adm_lb.configure(text=tr("pill_admin") if is_admin() else tr("pill_noadmin")),
                          adm_dt.configure(text_color=GOOD if is_admin() else WARN)))
    pw_lb, pw_dt = make_pill()
    pw_pill = {"src": "?"}

    def power_pill(src):
        if src == pw_pill["src"]:
            return
        pw_pill["src"] = src
        pw_lb.configure(text=tr("pill_ac") if src == "ac" else tr("pill_bat") if src == "battery" else tr("pill_power_unk"))
        pw_dt.configure(text_color=GOOD if src == "ac" else WARN)
    texts.append(lambda: (pw_pill.update(src="?"), power_pill(power_source())))
    md_lb, md_dt = make_pill()

    def mode_pill():
        m = mode_st["m"]
        key_ = "mode_wait" if not mode_st["known"] else "mode_" + (m or "unk")
        md_lb.configure(text=tr(key_).lstrip("● "))
        md_dt.configure(text_color=DIM if not mode_st["known"] else WARN if m in ("igpu", None) else ACC if m == "hybrid" else GOOD)
    texts.append(mode_pill)
    sub = ctk.CTkLabel(app, text="", font=(FONT, 12), text_color=DIM)
    sub.pack(anchor="w", padx=24)

    body = ctk.CTkFrame(app, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=16, pady=8)
    body.columnconfigure(0, weight=3)
    body.columnconfigure(1, weight=2)
    left = ctk.CTkFrame(body, fg_color="transparent")
    left.grid(row=0, column=0, sticky="nsew", padx=6)
    tab_box = ctk.CTkFrame(left, fg_color="transparent")
    tabs = {"core": ctk.CTkFrame(tab_box, fg_color="transparent"), "soc": ctk.CTkFrame(tab_box, fg_color="transparent")}
    tab_box.columnconfigure(0, weight=1)
    for fr in tabs.values():
        fr.grid(row=0, column=0, sticky="nsew")
    tab_state = {"cur": "core"}

    def show_tab(label=None):
        """Obe zalozky su vytvorene naraz v tej istej bunke - prepnutie len vytiahne jednu navrch."""
        if label is not None:
            tab_state["cur"] = "core" if label == tr("tab_core") else "soc"
        tabs[tab_state["cur"]].tkraise()

    tab_seg = ctk.CTkSegmentedButton(left, values=[tr("tab_core"), tr("tab_soc")], command=show_tab,
                                     selected_color=SEL,
                                     selected_hover_color=SEL, text_color=TXT, unselected_color=CARD2)
    tab_seg.pack(fill="x", pady=(0, 2))
    tab_box.pack(fill="x")

    def tab_texts():
        tab_seg.configure(values=[tr("tab_core"), tr("tab_soc")])
        tab_seg.set(tr("tab_" + tab_state["cur"]))
    right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=16)
    right.grid(row=0, column=1, sticky="nsew", padx=6)

    # --- zakladny (odporucany) stav
    no_card = key is None
    rec, load_err = {"mv": 810, "pl": 45, "clk": 1400, "soc": 800, "socclk": 900, "mem": 736}, ""
    if not no_card:   # bez karty nevytvarat original.bin/.reg (zla cesta v .reg by nefungovala v Safe Mode)
        try:
            b_ = load_base(key)
            rec = {**read_fields(b_), **read_extra(b_)}
        except Exception as e:  # noqa: BLE001
            load_err = str(e)

    gauges = {}

    def refresh_sub():
        if not gauges:
            return
        sub.configure(text=tr("sub", rmv=rec["mv"], rpl=rec["pl"], rclk=rec["clk"], smv=STOCK_EFF["mv"], spl=STOCK_EFF["pl"],
                              sclk=STOCK_EFF["clk"], mv=gauges["mv"].value, pl=gauges["pl"].value, clk=gauges["clk"].value))

    def make_card(k, unit, get_vals, tab="core"):
        f = ctk.CTkFrame(tabs[tab], fg_color=CARD, corner_radius=16)
        f.pack(fill="x", pady=4)
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(8, 0))
        name = ctk.CTkLabel(top, text="", font=(FONT, 14), text_color=DIM)
        name.pack(side="left")
        val = ctk.CTkLabel(top, text="", font=(FONT, 22, "bold"), text_color=ACC)
        val.pack(side="right")
        delta = ctk.CTkLabel(f, text="", font=(FONT, 12), text_color=DIM, anchor="w")
        g = Gauge(f, get_vals, rec[k], STOCK_EFF[k])
        g.pack(fill="x", padx=10, pady=(2, 0))
        delta.pack(fill="x", padx=18, pady=(0, 6))
        gauges[k] = g

        def upd(full=True):
            v = g.value
            name.configure(text=tr("p_" + k))
            risky = is_risky(v, rec[k], STOCK_EFF[k])
            val.configure(text=f"{v} {unit}", text_color=AMB if risky else ACC)
            d = v - STOCK_EFF[k]
            txt = tr("delta", d=d, u=unit, p=d / STOCK_EFF[k] * 100) + (tr("oc_tag") if risky else "")
            delta.configure(text=txt, text_color=WARN if risky else GOOD if d < 0 else DIM)
            if full:
                g.draw()
        g.on_change = lambda: (upd(False), refresh_sub())
        texts.append(upd)
        texts.append(refresh_sub)

    make_card("mv", "mV", lambda: mv_values(calib))
    make_card("pl", "W", pl_values)
    make_card("clk", "MHz", clk_values)
    make_card("soc", "mV", soc_values, "soc")
    make_card("socclk", "MHz", socclk_values, "soc")
    base_for_vals = load_base(key) if not no_card and not load_err else None
    make_card("mem", "MHz", lambda: mem_values(base_for_vals), "soc")
    texts.append(tab_texts)
    show_tab()

    # --- predvolby
    pre = ctk.CTkFrame(left, fg_color="transparent")
    pre.pack(fill="x", pady=(4, 0))
    pre_lbl = ctk.CTkLabel(pre, text="", font=(FONT, 12), text_color=DIM)
    pre_lbl.pack(side="left", padx=(6, 6))
    texts.append(lambda: pre_lbl.configure(text=tr("pre_lbl")))

    def preset(name_key, mv, pl, clk, soc=None, socclk=None, mem=None):
        for k, v in (("mv", mv), ("pl", pl), ("clk", clk), ("soc", soc), ("socclk", socclk), ("mem", mem)):
            if v is None:
                continue
            if v in gauges[k].get_vals():
                gauges[k].set(v, True)
        if mv not in gauges["mv"].get_vals():
            q.put(tr("pre_need", name=tr(name_key), mv=mv))

    for tk_, *vals in PRESETS:
        bt = ctk.CTkButton(pre, text="", width=96, height=28, corner_radius=14, fg_color=CARD2, hover_color=ACC_D,
                           command=lambda t=tk_, v=vals: preset(t, *v))
        bt.pack(side="left", padx=2)
        texts.append(lambda b=bt, t=tk_: b.configure(text=tr(t)))
    note = ctk.CTkLabel(left, text="", font=(FONT, 11), text_color=DIM, anchor="w", justify="left", wraplength=560)
    note.pack(fill="x", padx=8, pady=(2, 0))
    texts.append(lambda: note.configure(text=tr("pre_note")))
    helpl = ctk.CTkLabel(left, text="", font=(FONT, 11), text_color=DIM, anchor="w", justify="left", wraplength=560)
    helpl.pack(fill="x", padx=8, pady=(8, 0))
    def calib_text():
        pts = ", ".join(str(m) for m in sorted(calib))
        var = formula_variants(calib)
        if formula_verified(calib) and len(var) == 1:
            st = tr("f_on", n=len(calib), r=tr("r_" + var[0]))
        elif formula_verified(calib):
            st = tr("f_part", n=len(calib), next=next_capture(calib))
        elif var:
            st = tr("f_off", pts=pts, left=FORMULA_MIN - len(calib), next=next_capture(calib))
        else:
            st = tr("f_bad", pts=pts)
        helpl.configure(text=tr("help_cap") + "\n" + st)
    texts.append(calib_text)

    # --- zive hodnoty
    live_t = ctk.CTkLabel(right, text="", font=(FONT, 15, "bold"), text_color=TXT)
    live_t.pack(anchor="w", padx=16, pady=(14, 2))
    texts.append(lambda: live_t.configure(text=tr("live")))
    sparks = {"temp": Spark(right, SP_TEMP), "clk": Spark(right, SP_CLK), "pw": Spark(right, GOOD), "volt": Spark(right, WARN, "{:.3f}")}
    for k, (tk_, unit) in {"temp": ("l_temp", "°C"), "clk": ("l_clk", "MHz"), "pw": ("l_pw", "W"), "volt": ("l_volt", "V")}.items():
        sparks[k].title_key, sparks[k].unit = tk_, unit
        sparks[k].pack(fill="x", padx=14, pady=2)
        texts.append(sparks[k].draw)
    hwlab = ctk.CTkLabel(right, text="", font=(FONT, 11), text_color=DIM, wraplength=330, justify="left")
    hwlab.pack(anchor="w", padx=16, pady=(2, 12))
    hw_state = {"k": "hw_none"}
    texts.append(lambda: hwlab.configure(text=tr(hw_state["k"])))

    # --- profily siet / bateria
    profiles = load_profiles()
    prof = ctk.CTkFrame(right, fg_color=CARD2, corner_radius=12)
    prof.pack(fill="x", padx=12, pady=(0, 12))
    ph = ctk.CTkFrame(prof, fg_color="transparent")
    ph.pack(fill="x", padx=10, pady=(8, 2))
    prof_t = ctk.CTkLabel(ph, text="", font=(FONT, 13, "bold"), text_color=TXT)
    prof_t.pack(side="left")
    power_sw = ctk.CTkSwitch(ph, text="", progress_color=ACC, font=(FONT, 11), command=lambda: toggle_power())
    power_sw.pack(side="right")
    if profiles["auto"]:
        power_sw.select()
    texts.append(lambda: prof_t.configure(text=tr("prof_title")))
    texts.append(lambda: power_sw.configure(text=tr("sw_power")))
    slot_lbl = {}
    for slot in SLOTS:
        r = ctk.CTkFrame(prof, fg_color="transparent")
        r.pack(fill="x", padx=10, pady=2)
        nm = ctk.CTkLabel(r, text="", font=(FONT, 12), text_color=TXT, anchor="w")
        nm.pack(side="left")
        # hodnoty pod nazvom na celu sirku stlpca (vedla tlacidiel sa lamali do 4 riadkov)
        vl = ctk.CTkLabel(prof, text="", font=(FONT, 11), text_color=DIM, anchor="w", justify="left")
        vl.pack(fill="x", padx=12, pady=(0, 4))
        sv = ctk.CTkButton(r, text="", width=62, height=24, corner_radius=12, fg_color=CARD, hover_color=ACC_D,
                           command=lambda s_=slot: save_slot(s_))
        sv.pack(side="right", padx=(4, 0))
        ld = ctk.CTkButton(r, text="", width=62, height=24, corner_radius=12, fg_color=CARD, hover_color=ACC_D,
                           command=lambda s_=slot: load_slot(s_))
        ld.pack(side="right")
        slot_lbl[slot] = vl
        texts.append(lambda n=nm, s_=slot, a=sv, b=ld: (n.configure(text=tr("slot_" + s_)),
                                                         a.configure(text=tr("b_save")), b.configure(text=tr("b_load"))))
    pw_lbl = ctk.CTkLabel(prof, text="", font=(FONT, 11), text_color=DIM, anchor="w")
    pw_lbl.pack(fill="x", padx=10, pady=(2, 8))

    def refresh_profiles():
        for s_, lb in slot_lbl.items():
            p_ = profiles.get(s_)
            lb.configure(text=(f'{p_["mv"]} mV · {p_["pl"]} W · {p_["clk"]} MHz'
                               + (f'\nSoC {p_["soc"]} mV / {p_.get("socclk", "–")} MHz · mem {p_.get("mem", "–")} MHz'
                                  if p_.get("soc") is not None else "")) if p_ else tr("slot_empty"))
    texts.append(refresh_profiles)

    # --- ovladanie
    ctl = ctk.CTkFrame(app, fg_color=CARD, corner_radius=16)
    ctl.pack(fill="x", padx=22, pady=(4, 6))
    ncol = 6
    temp = ctk.CTkSwitch(ctl, text="", progress_color=ACC, font=(FONT, 12))
    temp.select()
    temp.grid(row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(12, 4))
    auto = ctk.CTkSwitch(ctl, text="", progress_color=ACC, font=(FONT, 12), command=lambda: toggle_auto())
    auto.grid(row=1, column=0, columnspan=3, sticky="w", padx=16, pady=(4, 8))
    texts.append(lambda: temp.configure(text=tr("sw_temp")))
    texts.append(lambda: auto.configure(text=tr("sw_auto")))
    dur_lbl = ctk.CTkLabel(ctl, text="", font=(FONT, 12), text_color=DIM)
    dur_lbl.grid(row=0, column=4, sticky="e", padx=(0, 6), pady=(12, 4))
    texts.append(lambda: dur_lbl.configure(text=tr("test_dur")))
    dur = ctk.CTkSegmentedButton(ctl, values=["3", "5", "10", "20"], width=160, selected_color=SEL,
                                 selected_hover_color=SEL, text_color=TXT, unselected_color=CARD2)
    dur.set("5")
    dur.grid(row=0, column=5, sticky="e", padx=(0, 16), pady=(12, 4))
    test_lbl = ctk.CTkLabel(ctl, text="", font=(FONT, 12, "bold"), text_color=ACC)
    test_lbl.grid(row=1, column=3, columnspan=3, sticky="e", padx=16, pady=(4, 8))
    for c in range(ncol):
        ctl.columnconfigure(c, weight=1)

    btns = []
    state = {"busy": False}
    test = {"run": False, "stop": False, "samples": []}
    session = {"t0": None, "p": None}   # posledne uplatnenie v tomto behu (potvrdenie stability)

    def mkbtn(col, key_, cmd, **kw):
        bt = ctk.CTkButton(ctl, text="", command=cmd, height=36, corner_radius=18, font=(FONT, 13, "bold"), **kw)
        bt.grid(row=2, column=col, padx=6, pady=(4, 14), sticky="ew")
        texts.append(lambda: bt.configure(text=tr(key_)))
        return bt

    box = ctk.CTkTextbox(app, height=110, fg_color=CARD, text_color=DIM, font=("Consolas", 11), corner_radius=12)
    box.pack(fill="x", padx=22, pady=(0, 16))

    def say(m):
        q.put(m)

    gpu_btns = []   # tlacidla, ktore restartuju Radeon - zamknute v t2-gmux rezime iGPU

    def refresh_buttons():
        for bt in btns:
            locked = state["busy"] or test["run"] or no_card or (gpu_locked() and bt in gpu_btns)
            bt.configure(state="disabled" if locked else "normal")
        test_btn.configure(state="disabled" if state["busy"] and not test["run"] or no_card or gpu_locked() else "normal",
                           text=tr("b_test_stop") if test["run"] else tr("b_test"))

    def busy(on):
        state["busy"] = on
        refresh_buttons()

    def work(fn):
        busy(True)
        say(tr("working"))

        def run():
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                say(tr("err", e=e))
            q.put(("done", None))
        threading.Thread(target=run, daemon=True).start()

    def r_txt(ok):
        return tr("r_ok") if ok else tr("r_fail")

    def selected():
        return tuple(gauges[k].value for k in ("mv", "pl", "clk"))

    EXTRA_KEYS = ("soc", "socclk", "mem")

    def extras_now():
        return {k_: gauges[k_].value for k_ in EXTRA_KEYS}

    def warn_extra(e):
        if e["socclk"] > 900 and e["soc"] <= 800:
            say(tr("warn_socclk", **e))
        elif e["soc"] < 800:
            say(tr("warn_soclow", **e))
        if e["mem"] > 750:
            say(tr("warn_mem", **e))

    def confirm_risky(mv, pl, clk):
        risky = any(is_risky(v, rec[k], STOCK_EFF[k]) for k, v in (("mv", mv), ("pl", pl), ("clk", clk)))
        risky = risky or any(is_risky(v, rec[k], STOCK_EFF[k]) for k, v in extras_now().items())
        return not risky or messagebox.askokcancel(tr("oc_title"), tr("oc_text"))

    def current_slot():
        return "battery" if profiles["auto"] and power_source() == "battery" else "ac"

    def do_apply():
        mv, pl, clk = selected()
        if not confirm_risky(mv, pl, clk):
            return
        apply_values(mv, pl, clk, save_to=current_slot())

    def apply_values(mv, pl, clk, save_to=None, extra=None):
        """extra=None: SoC/pamat z posuvnikov; dict (z profilu): chybajuce = hodnota z odporucanej tabulky."""
        tmp = bool(temp.get())
        extra = extras_now() if extra is None else {k_: extra.get(k_) for k_ in EXTRA_KEYS}

        def fn():
            base = load_base(key)
            new = apply_fields(base, mv, pl, clk, calib, **extra)
            eff = read_extra(new)
            p = {"mv": mv, "pl": pl, "clk": clk, **eff}
            soc = eff["soc"]
            mark_pending(p)                     # zmaze sa az po STABLE_SECS bez padu ovladaca
            t0 = time.time()
            ok, out = apply_live(key, base, new, tmp)
            log(f"apply {mv}/{pl}/{clk} temp={tmp} slot={save_to} soc={soc} restart={ok}")
            say(tr("applied", mv=mv, pl=pl, clk=clk, **eff, mode=tr("m_temp") if tmp else tr("m_perm"), r=r_txt(ok)))
            warn_extra(eff)
            if save_to:
                profiles[save_to] = p
                save_profiles(profiles)
                q.put(("profiles", None))
                say(tr("slot_saved", slot=tr("slot_" + save_to), **p))
            if out:
                say(out)
            if ok:
                accept_driver(key)
                session.update(t0=t0, p=p)
                q.put(("confirm", t0))
        work(fn)

    def check_stable(t0):
        if session["t0"] != t0:              # medzitym novsie uplatnenie
            return

        def run():
            p = session["p"]
            if tdr_since(t0):
                say(tr("pend_tdr"))
                write_table(key, load_base(key))
                ok, _ = restart_gpu()
                if ok:
                    wait_gpu_ready()
                log(f"TDR po uplatneni {p} -> vratene odporucane")
            else:
                clear_pending()
                say(tr("pend_ok", m=STABLE_SECS // 60, **p))
            session["t0"] = None
        threading.Thread(target=run, daemon=True).start()

    def do_factory():
        """Natrvalo spat na povodny BIOS: zmaze PP_PhmSoftPowerPlayTable (ovladac pouzije tabulku z VBIOS)."""
        msg = tr("fac_text") + ("\n\n" + tr("fac_auto") if task_exists() else "")
        if not messagebox.askokcancel(tr("fac_title"), msg):
            return

        def fn():
            session["t0"] = None
            try:
                delete_table(key)
            except FileNotFoundError:
                pass                                    # uz je tovarensky stav
            clear_pending()
            ok, _ = restart_gpu()
            if ok:
                wait_gpu_ready()
            log(f"factory restore restart={ok}")
            say(tr("fac_done", r=r_txt(ok)))
            q.put(("factory", None))
        work(fn)

    def do_restore():
        def fn():
            session["t0"] = None
            write_table(key, load_base(key))
            ok, _ = restart_gpu()
            if ok:
                wait_gpu_ready()
            log(f"restore -> odporucane restart={ok}")
            say(tr("restore_done", r=r_txt(ok)))
        work(fn)

    def do_capture():
        """Import z MPT: hodnoty do posuvnikov + kalibracia napatia; register hned spat na odporucane."""
        try:
            base, table = load_base(key), read_table(key)
        except Exception as e:  # noqa: BLE001
            say(tr("err", e=e))
            return
        try:
            mv, v, f = capture_point(table, base)
            calib[mv] = v
            save_calib(calib)
            e = formula_expected(mv)
            log(f"import z MPT {f} pole590={v} (vzorec {e})")
            skipped = []
            for k, unit in (("mv", "mV"), ("pl", "W"), ("clk", "MHz"), ("soc", "mV SoC"), ("socclk", "MHz SoC"),
                            ("mem", "MHz mem")):
                if f[k] in gauges[k].get_vals():
                    gauges[k].set(f[k], True)
                else:
                    skipped.append(f"{f[k]} {unit}")
            say(tr("cap_ok", v=v, **f))
            say(tr("cap_f_yes") if v in (link_ceil(mv), link_round(mv)) else tr("cap_f_no", e=e))
            if skipped:
                say(tr("cap_skip", what=", ".join(skipped)))
            for g in gauges.values():
                g.draw()
            calib_text()
        except Exception as e:  # noqa: BLE001
            log(f"import z MPT odmietnuty: {e}")
            say(tr("err", e=e))
        finally:
            if table != base:
                write_table(key, base)       # tabulka z MPT nebola aktivna (bez restartu GPU) - nenechat ju v registri
                say(tr("cap_reg"))

    def do_test():
        if test["run"]:
            test["stop"] = True
            return
        mv, pl, clk = selected()
        extra = extras_now()
        if not confirm_risky(mv, pl, clk):
            return
        secs = int(dur.get()) * 60
        test.update(run=True, stop=False, samples=[])
        session["t0"] = None
        refresh_buttons()

        def run():
            try:
                base = load_base(key)
                new = apply_fields(base, mv, pl, clk, calib, **extra)
                say(tr("working"))
                warn_extra(extra)
                ok, _ = apply_live(key, base, new, True)   # docasne: pad/restart PC vrati odporucane
                if not ok:
                    say(tr("test_fail"))
                    return
                t0 = time.time()
                test["samples"] = []
                say(tr("test_start", mv=mv, pl=pl, clk=clk, m=secs // 60))
                if mode_st["m"] == "hybrid":
                    say(tr("test_hybrid"))
                end, result, last = t0 + secs, "pass", 0.0
                while time.time() < end:
                    if test["stop"]:
                        result = "stop"
                        break
                    if time.time() - last >= 10:
                        last = time.time()
                        if tdr_since(t0):
                            result = "tdr"
                            break
                    left = int(end - time.time())
                    mt = evaluate_test(test["samples"], pl, clk)["max_temp"]
                    q.put(("tick", tr("test_tick", m=left // 60, s=left % 60,
                                      extra="" if mt is None else f" · max {mt:.0f} °C")))
                    time.sleep(1)
                el = int(time.time() - t0)
                summ = evaluate_test(test["samples"], pl, clk)
                fmt = lambda v, f: "–" if v is None else f.format(v)  # noqa: E731
                sum_txt = tr("test_sum", t=fmt(summ["max_temp"], "{:.0f}"), c=fmt(summ["avg_clk"], "{:.0f}"),
                             p=fmt(summ["avg_pw"], "{:.1f}"))
                if result == "tdr":
                    write_table(key, base)
                    ok2, _ = restart_gpu()
                    if ok2:
                        wait_gpu_ready()
                    say(tr("test_tdr", mv=mv, clk=clk))
                elif result == "stop":
                    say(tr("test_stop", t=f"{el // 60}:{el % 60:02d}"))
                else:
                    say(tr("test_pass", mv=mv, pl=pl, clk=clk, m=secs // 60, sum=sum_txt))
                    if summ["loaded"] is False:
                        say(tr("test_noload"))
                        if mode_st["m"] == "hybrid":
                            say(tr("test_hybrid"))
                    elif summ["loaded"] is None:
                        say(tr("test_unknown"))
                    else:
                        nxt = next_lower_mv(mv, calib)
                        say(tr("test_next", mv=nxt) if nxt else tr("test_next_cap"))
                add_test_result({"t": datetime.datetime.now().isoformat(timespec="seconds"), "mv": mv, "pl": pl,
                                 "clk": clk, "secs": el, "result": result, **summ})
                log(f"test {mv}/{pl}/{clk} {result} {el}s {summ}")
            except Exception as e:  # noqa: BLE001
                say(tr("err", e=e))
            finally:
                test["run"] = False
                q.put(("tick", ""))
                q.put(("done", None))
        threading.Thread(target=run, daemon=True).start()

    def save_slot(slot):
        mv, pl, clk = selected()
        try:
            check_targets(mv, pl, clk, calib, **extras_now())
        except ValueError as e:
            say(tr("err", e=e))
            return
        profiles[slot] = {"mv": mv, "pl": pl, "clk": clk, **extras_now()}
        save_profiles(profiles)
        refresh_profiles()
        say(tr("slot_saved", slot=tr("slot_" + slot), **profiles[slot]))

    def load_slot(slot):
        p_ = profiles.get(slot)
        if not p_:
            say(tr("slot_none", slot=tr("slot_" + slot)))
            return
        preset("slot_" + slot, p_["mv"], p_["pl"], p_["clk"], p_.get("soc"), p_.get("socclk"), p_.get("mem"))

    def toggle_power():
        profiles["auto"] = bool(power_sw.get())
        save_profiles(profiles)
        say(tr("power_on" if profiles["auto"] else "power_off"))
        if profiles["auto"] and not profiles.get("battery"):
            say(tr("power_need_bat"))

    pw = {"src": power_source(), "cand": None, "since": 0.0}

    def power_tick():
        src = power_source()
        power_pill(src)
        pw_lbl.configure(text=tr("pw_now", src=tr("src_" + src) if src else tr("src_unk")))
        if src is None or src == pw["src"]:
            pw["cand"] = None
            return
        if pw["cand"] != src:
            pw["cand"], pw["since"] = src, time.time()
            return
        if time.time() - pw["since"] < SWITCH_DEBOUNCE:
            return
        if not profiles["auto"] or no_card or gpu_locked():
            pw["src"], pw["cand"] = src, None
            return
        if state["busy"] or test["run"]:
            return                               # prepne sa az po skonceni prace/testu
        pw["src"], pw["cand"] = src, None
        slot, p_ = profile_for(profiles, src)
        if p_:
            say(tr("power_switch", src=tr("src_" + src), slot=tr("slot_" + slot)))
            apply_values(p_["mv"], p_["pl"], p_["clk"], extra=p_)

    def toggle_auto():
        on = bool(auto.get())
        say(tr("auto_on" if on else "auto_off", r=r_txt(autostart(on))))

    def open_dir():
        DIR.mkdir(exist_ok=True)
        if not DEMO:
            subprocess.Popen(["explorer", str(DIR)])

    gpu_btns.append(mkbtn(0, "b_apply", do_apply, fg_color=ACC, text_color=ACC_T, hover_color=ACC_HOV))
    test_btn = ctk.CTkButton(ctl, text="", command=do_test, height=36, corner_radius=18, font=(FONT, 13, "bold"),
                             fg_color=ACC_D, hover_color=SEL)
    test_btn.grid(row=2, column=1, padx=6, pady=(4, 14), sticky="ew")
    gpu_btns.append(mkbtn(2, "b_restore", do_restore, fg_color=CARD2, hover_color=ACC_D))
    gpu_btns.append(mkbtn(3, "b_factory", do_factory, fg_color=CARD2, hover_color=ACC_D))
    btns.extend(gpu_btns)
    btns.append(mkbtn(4, "b_capture", do_capture, fg_color=CARD2, hover_color=ACC_D))   # len register - povolene vzdy
    mkbtn(5, "b_folder", open_dir, fg_color=CARD2, hover_color=ACC_D)   # priecinok je dostupny vzdy
    texts.append(refresh_buttons)

    seen = {"sha": None, "t": 0.0}

    def sync_table(startup=False):
        """Posuvniky podla skutocneho stavu tabuliek (register + s cim bezi ovladac). Pri starte vzdy; po navrate
        do okna len ak sa register zmenil mimo appky (napr. zapis v MPT pocas behu appky)."""
        if no_card or (not startup and (state["busy"] or test["run"])):
            return
        try:
            try:
                reg = read_table(key)
            except FileNotFoundError:
                reg = None
            sh = tsha(reg)
            if not startup and sh == seen["sha"]:
                return
            rs = read_json(REGSTATE, {})
            seen["sha"] = sh
            if not startup and isinstance(rs, dict) and rs.get("w") == sh:
                return                                   # zapisala to appka (alebo agent) - nic nove
            st = table_state(reg, load_base(key), rs, boot_time())
        except Exception as e:  # noqa: BLE001
            if startup:
                say(tr("st_bad", e=e))
            return
        near = []
        for k_, v_ in st["show"].items():
            vals = gauges[k_].get_vals()
            nv = min(vals, key=lambda a: abs(a - v_))
            if nv != v_:
                near.append(f"{v_} → {nv}")
            gauges[k_].set(nv, True)
        for g in gauges.values():
            g.draw()
        log(f"stav tabulky: {st['k']} ext={st['ext']} temp={st['temp']} reg={st['reg']} run={st['run']}")
        if startup or not st["ext"]:
            say(tr(st["k"], v=vals_text(st["reg"])))
            if st["ext"]:
                say(tr("st_ext"))
        else:
            say(tr("st_ext_live", v=vals_text(st["reg"])))
        if st["temp"]:
            say(tr("st_temp", v=vals_text(st["show"])))
        if st["run"] is not None:
            say(tr("st_run", v=vals_text(st["run"])))
        elif not startup and st["ext"]:
            say(tr("st_pend"))              # MPT zapisuje bez restartu GPU
        if st["other"]:
            o = st["other"]
            say(tr("st_other", offs=", ".join(map(str, o[:8])) + (" …" if len(o) > 8 else "")))
        if near:
            say(tr("st_near", what=", ".join(near)))

    def on_focus(e=None):
        if time.time() - seen["t"] < 1.5:
            return
        seen["t"] = time.time()
        sync_table()

    def pump():
        try:
            while True:
                m = q.get_nowait()
                if isinstance(m, tuple):
                    if m[0] == "done":
                        busy(False)
                    elif m[0] == "tick":
                        test_lbl.configure(text=m[1])
                    elif m[0] == "profiles":
                        refresh_profiles()
                    elif m[0] == "mode":                # rezim grafiky zisteny na pozadi
                        mode_st.update(m=m[1], known=True)
                        log(f"rezim grafiky: {m[1]}")
                        mode_pill()
                        refresh_buttons()
                        if m[1] == "igpu":
                            say(tr("igpu_lock"))
                    elif m[0] == "factory":             # posuvniky na to, co je teraz aktivne
                        for k_, v_ in STOCK_EFF.items():
                            if v_ in gauges[k_].get_vals():
                                gauges[k_].set(v_, True)
                    elif m[0] == "confirm":
                        app.after(STABLE_SECS * 1000, lambda t=m[1]: check_stable(t))
                    elif m[0] == "tray_show":
                        from_tray()
                    elif m[0] == "tray_quit":
                        on_close()
                        return
                else:
                    box.insert("end", m + "\n")
                    box.see("end")
        except queue.Empty:
            pass
        app.after(150, pump)

    def poll():
        power_tick()
        data, hw_state["k"] = (None, "hw_igpu") if mode_st["m"] == "igpu" else live.read()
        hwlab.configure(text=tr(hw_state["k"]))
        for k, s in sparks.items():
            s.push(data.get(k) if data else None)
        if test["run"] and data:
            test["samples"].append(dict(data))
        if tray_state["hidden"]:                    # tooltip ikony v tray = aktualne hodnoty
            tip = "GPU Undervolt"
            if data:
                tip += "".join(f" · {fm.format(data[k])} {u}" for k, fm, u in
                               (("temp", "{:.0f}", "°C"), ("clk", "{:.0f}", "MHz"), ("pw", "{:.0f}", "W")) if k in data)
            tray.title(tip)
        app.after(1000, poll)

    tray, tray_state = Tray(q, "GPU Undervolt", ICON + ".png"), {"hidden": False, "warned": False}

    def to_tray(event=None):
        """Minimalizacia -> okno sa schova, ostane ikona v oblasti oznameni."""
        if event is not None and event.widget is not app:
            return
        if tray_state["hidden"] or app.state() != "iconic":
            return
        if not tray.show(tr("tray_open"), tr("tray_quit")):
            if not tray_state["warned"]:
                tray_state["warned"] = True
                say(tr("tray_none"))
            return
        tray_state["hidden"] = True
        app.withdraw()

    def from_tray():
        tray_state["hidden"] = False
        tray.hide()
        app.deiconify()
        app.state("normal")
        lock_window_frame(app)
        app.lift()
        app.focus_force()

    app.bind("<Unmap>", to_tray)
    app.bind("<Map>", lambda e: lock_window_frame(app) if e.widget is app else None)

    def on_close():
        # normalne zatvorenie okna = system nespadol; ak od uplatnenia nebol TDR, profil sa potvrdi
        test["stop"] = True
        if session["t0"] is not None and read_json(PENDING):
            try:
                if not tdr_since(session["t0"]):
                    clear_pending()
            except Exception:  # noqa: BLE001
                pass
        tray.stop()
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", on_close)
    if task_exists():
        auto.select()
        # uloha zo starsej verzie (schtasks) nebezi na baterii a ma casovy limit -> prepisat novymi nastaveniami
        threading.Thread(target=lambda: log(f"autostart upgrade: {autostart(True)}"), daemon=True).start()
    retext()
    if load_err:
        say(tr("load_fail", e=load_err))
    if not is_admin():
        say(tr("no_admin"))
    if no_card:
        say(tr("no_gpu"))
    else:
        say(tr("k_found", key=key, dir=DIR) + (tr("demo") if DEMO else ""))
        ch = driver_change(key)
        if ch:
            say(tr("drv_changed", old=ch[0], new=ch[1]))
        sync_table(startup=True)
        app.bind("<FocusIn>", on_focus, "+")
    nt = read_json(NOTICE)
    if isinstance(nt, dict) and nt.get("k") in STR["sk"]:
        p = nt.get("p")
        if isinstance(p, dict):
            nt["p"] = f'{p.get("mv")} mV / {p.get("pl")} W / {p.get("clk")} MHz'
        say(tr(nt.pop("k"), **nt))
    try:
        NOTICE.unlink()
    except FileNotFoundError:
        pass
    retext()
    pump()
    poll()
    def reveal():
        try:
            app.attributes("-alpha", 1.0)
        except Exception:  # noqa: BLE001
            pass
        lock_window_frame(app)      # moznost A: okraje sa netahaju (Tk pri tom trha), maximalizacia ostava
        app.lift()
    app.after(120, reveal)          # po spusteni mainloop (customtkinter vtedy nastavuje titulok okna)
    app.mainloop()
    return restart["yes"]


if __name__ == "__main__":
    if not DEMO:
        if sys.platform != "win32":
            sys.exit("This tool runs on Windows only (use --demo for a preview).")
        if not is_admin():
            args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join(f'"{a}"' for a in args), None, 1)
            sys.exit()
    if "--agent" in sys.argv or "--apply-profile" in sys.argv:   # --apply-profile = uloha zo starsej verzie
        run_agent()
    else:
        while run_gui():                                          # True = zmena temy -> okno znova
            pass
