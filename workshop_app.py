import html
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox
import customtkinter as ctk
from PIL import Image, ImageDraw
import requests

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("green")

STEAM_STORE_SEARCH = "https://store.steampowered.com/api/storesearch/"
STEAM_BROWSE = "https://steamcommunity.com/workshop/browse/"
STEAM_DETAILS = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
STEAMCMD_URL = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip"

SORT_MODES = {
    "Most Subscribed": "totaluniquesubscribers",
    "Top Rated": "toprated",
    "Most Recent": "mostrecent",
    "Trending": "trend"
}

PALETTE = {
    "bg": "#0c0d11",
    "sidebar": "#14161d",
    "card": "#1a1d26",
    "card_border": "#252936",
    "badge_bg": "#222735",
    "badge_text": "#94a3b8",
    "green": "#1bd96a",
    "green_hover": "#16b858",
    "pink": "#f43f5e",
    "pink_hover": "#e11d48",
    "text": "#f3f4f6",
    "subtext": "#9ca3af",
    "console": "#08090c"
}

DATA_DIR = os.path.join(os.path.expanduser("~"), "AppData", "Local", "WorkshopHub")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
STEAMCMD_PATH = os.path.join(DATA_DIR, "steamcmd")
ICON_PATH = os.path.join(DATA_DIR, "app.ico")

for d in (DATA_DIR, STEAMCMD_PATH):
    os.makedirs(d, exist_ok=True)

DEFAULTS = {
    "game_name": "People Playground",
    "appid": "1118200",
    "game_dir": os.path.join(os.path.expanduser("~"), "Documents", "People.Playground.Build.22076723"),
    "download_dir": os.path.join(os.path.expanduser("~"), "Downloads", "WorkshopMods"),
    "auto_install": True,
    "sort_mode": "Most Subscribed",
    "donation_url": "https://boosty.to/pingrdev"
}

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9"
})
adapter = requests.adapters.HTTPAdapter(pool_connections=10, pool_maxsize=10)
session.mount("https://", adapter)

pool = ThreadPoolExecutor(max_workers=4)


def is_safe_path(base_dir, target_path):
    base = os.path.abspath(base_dir)
    target = os.path.abspath(target_path)
    return os.path.commonpath([base]) == os.path.commonpath([base, target])


def sanitize_filename(name):
    cleaned = re.sub(r'[\\/*?:"<>|\r\n\t]', "", name)
    cleaned = re.sub(r'\.\.+', "", cleaned).strip()
    return cleaned if cleaned else "Mod"


def round_corners(raw_bytes, size=(76, 76), radius=10):
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA").resize(size, Image.Resampling.BILINEAR)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0], size[1]), radius=radius, fill=255)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask=mask)
    return out


def generate_app_icon():
    if not os.path.exists(ICON_PATH):
        try:
            sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
            images = []
            for s in sizes:
                img = Image.new("RGBA", s, (0, 0, 0, 0))
                draw = ImageDraw.Draw(img)
                pad = max(1, s[0] // 16)
                draw.rounded_rectangle((pad, pad, s[0] - pad, s[1] - pad), radius=s[0] // 5, fill="#12151c", outline="#1bd96a", width=max(1, s[0] // 24))
                # Stylized central bolt/mark
                cx, cy = s[0] // 2, s[1] // 2
                w = s[0] // 4
                poly = [
                    (cx + w // 3, cy - w),
                    (cx - w, cy + w // 6),
                    (cx, cy + w // 6),
                    (cx - w // 3, cy + w),
                    (cx + w, cy - w // 6),
                    (cx, cy - w // 6)
                ]
                draw.polygon(poly, fill="#1bd96a")
                images.append(img)
            images[0].save(ICON_PATH, format="ICO", sizes=[(im.width, im.height) for im in images])
            # Also save to current dir for PyInstaller
            images[0].save("app.ico", format="ICO", sizes=[(im.width, im.height) for im in images])
        except Exception:
            pass


generate_app_icon()


class WorkshopHub(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Workshop Hub")
        self.geometry("1440x890")
        self.minsize(1100, 720)
        self.configure(fg_color=PALETTE["bg"])

        if os.path.exists(ICON_PATH):
            try:
                self.iconbitmap(ICON_PATH)
            except Exception:
                pass

        self.cfg = self.load_cfg()
        self.img_cache = {}
        self.active_mod = None
        self.page = 1

        self.init_placeholders()
        self.build_ui()

    def load_cfg(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        return {**DEFAULTS, **loaded}
            except Exception:
                pass
        return DEFAULTS.copy()

    def save_cfg(self):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=2)
        except Exception:
            pass

    def init_placeholders(self):
        def _make_ph(size, radius):
            img = Image.new("RGBA", size, color="#1a1d26")
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle((0, 0, size[0], size[1]), radius=radius, fill="#181b24", outline="#252936", width=1)
            cx, cy = size[0] // 2, size[1] // 2
            r = size[0] // 5
            draw.rectangle((cx - r, cy - r, cx + r, cy + r), outline="#333a4d", width=1)
            return ctk.CTkImage(light_image=img, dark_image=img, size=size)

        self.ph_card = _make_ph((76, 76), 10)
        self.ph_hero = _make_ph((120, 120), 14)

    def build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, corner_radius=16, fg_color=PALETTE["sidebar"], border_color=PALETTE["card_border"], border_width=1, width=310)
        self.sidebar.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=16)
        self.sidebar.grid_propagate(False)

        head = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(16, 10))
        ctk.CTkLabel(head, text="⚡", font=ctk.CTkFont(size=22), text_color=PALETTE["green"]).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(head, text="Workshop Hub", font=ctk.CTkFont(size=18, weight="bold"), text_color=PALETTE["text"]).pack(side="left")

        ctk.CTkLabel(self.sidebar, text="TARGET GAME", font=ctk.CTkFont(size=10, weight="bold"), text_color=PALETTE["badge_text"]).pack(anchor="w", padx=16, pady=(4, 2))
        game_box = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        game_box.pack(fill="x", padx=16, pady=(0, 6))

        self.game_name_entry = ctk.CTkEntry(game_box, placeholder_text="Game name...", corner_radius=10, height=36, fg_color="#20242e", border_color=PALETTE["card_border"])
        self.game_name_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.game_name_entry.insert(0, str(self.cfg.get("game_name", "People Playground")))
        self.game_name_entry.bind("<Return>", lambda _: self.search_game())

        ctk.CTkButton(game_box, text="Find", width=50, height=36, corner_radius=10, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", font=ctk.CTkFont(size=11, weight="bold"), command=self.search_game).pack(side="right")

        self.game_drop = ctk.CTkComboBox(self.sidebar, values=[f"{self.cfg.get('game_name', 'Game')} (ID: {self.cfg.get('appid', '0')})"], corner_radius=10, height=34, fg_color="#20242e", border_color=PALETTE["card_border"], dropdown_fg_color="#1a1d26", command=self.on_game_picked)
        self.game_drop.pack(fill="x", padx=16, pady=(0, 4))

        self.appid_entry = ctk.CTkEntry(self.sidebar, placeholder_text="App ID", corner_radius=10, height=30, fg_color="#181a20", border_color="#222530", font=ctk.CTkFont(size=11), text_color="#717a8c")
        self.appid_entry.insert(0, str(self.cfg.get("appid", "1118200")))
        self.appid_entry.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkLabel(self.sidebar, text="GAME DIRECTORY", font=ctk.CTkFont(size=10, weight="bold"), text_color=PALETTE["badge_text"]).pack(anchor="w", padx=16, pady=(2, 2))
        dir_box = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        dir_box.pack(fill="x", padx=16, pady=(0, 4))

        self.game_dir_entry = ctk.CTkEntry(dir_box, placeholder_text="Path to Game Folder...", corner_radius=10, height=34, fg_color="#20242e", border_color=PALETTE["card_border"], font=ctk.CTkFont(size=10))
        self.game_dir_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.game_dir_entry.insert(0, str(self.cfg.get("game_dir", "")))

        ctk.CTkButton(dir_box, text="Browse", width=55, height=34, corner_radius=10, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", font=ctk.CTkFont(size=11, weight="bold"), command=self.browse_game_dir).pack(side="right")

        self.auto_install_sw = ctk.CTkSwitch(self.sidebar, text="Auto-Install to 'Mods' folder", font=ctk.CTkFont(size=11), text_color=PALETTE["text"], progress_color=PALETTE["green"], command=self.sync_settings)
        self.auto_install_sw.pack(anchor="w", padx=16, pady=(2, 10))
        if self.cfg.get("auto_install", True):
            self.auto_install_sw.select()

        ctk.CTkLabel(self.sidebar, text="DIRECT WORKSHOP URL / ID", font=ctk.CTkFont(size=10, weight="bold"), text_color=PALETTE["badge_text"]).pack(anchor="w", padx=16, pady=(4, 2))
        self.direct_entry = ctk.CTkEntry(self.sidebar, placeholder_text="Paste link and hit Enter", corner_radius=10, height=32, fg_color="#181a20", border_color=PALETTE["card_border"], font=ctk.CTkFont(size=11))
        self.direct_entry.pack(fill="x", padx=16, pady=(0, 10))
        self.direct_entry.bind("<Return>", lambda _: self.fetch_direct_id())

        ctk.CTkButton(self.sidebar, text="📁 Open Game Mods Folder", height=34, corner_radius=10, fg_color="#1e2330", hover_color="#282f42", font=ctk.CTkFont(size=11, weight="bold"), command=self.open_mods_dir).pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkButton(self.sidebar, text="💖 Support / Donate", height=34, corner_radius=10, fg_color=PALETTE["pink"], hover_color=PALETTE["pink_hover"], font=ctk.CTkFont(size=11, weight="bold"), command=self.safe_open_donation).pack(fill="x", padx=16, pady=(0, 12))

        self.tabs = ctk.CTkTabview(self, corner_radius=16, fg_color=PALETTE["bg"], segmented_button_fg_color="#161822", segmented_button_selected_color=PALETTE["green"], segmented_button_selected_hover_color=PALETTE["green_hover"], text_color=PALETTE["text"])
        self.tabs.grid(row=0, column=1, sticky="nsew", padx=(0, 16), pady=12)

        self.tab_browse = self.tabs.add("🔍 Explore Workshop")
        self.tab_installed = self.tabs.add("📦 Installed Mods")
        self.tab_settings = self.tabs.add("⚙️ Settings")

        self.init_browse_tab()
        self.init_installed_tab()
        self.init_settings_tab()

    def safe_open_donation(self):
        url = str(self.cfg.get("donation_url", "https://boosty.to/pingrdev")).strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme in ("http", "https"):
            webbrowser.open(url)

    def init_browse_tab(self):
        self.tab_browse.grid_columnconfigure(0, weight=3)
        self.tab_browse.grid_columnconfigure(1, weight=2)
        self.tab_browse.grid_rowconfigure(1, weight=1)

        fbar = ctk.CTkFrame(self.tab_browse, fg_color="transparent")
        fbar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        fbar.grid_columnconfigure(0, weight=1)

        self.mod_search = ctk.CTkEntry(fbar, placeholder_text="Filter mods by title or keywords...", corner_radius=10, height=36, fg_color="#1a1d26", border_color=PALETTE["card_border"])
        self.mod_search.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.mod_search.bind("<Return>", lambda _: self.run_search(reset=True))

        self.sort_box = ctk.CTkComboBox(fbar, values=list(SORT_MODES.keys()), corner_radius=10, height=36, fg_color="#1a1d26", border_color=PALETTE["card_border"], dropdown_fg_color="#181a20")
        self.sort_box.set(self.cfg.get("sort_mode", "Most Subscribed"))
        self.sort_box.grid(row=0, column=1, padx=(0, 8))

        ctk.CTkButton(fbar, text="Search", width=85, height=36, corner_radius=10, fg_color=PALETTE["green"], hover_color=PALETTE["green_hover"], text_color="#000000", font=ctk.CTkFont(size=12, weight="bold"), command=lambda: self.run_search(reset=True)).grid(row=0, column=2)

        mid = ctk.CTkFrame(self.tab_browse, fg_color="transparent")
        mid.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        mid.grid_rowconfigure(0, weight=1)
        mid.grid_columnconfigure(0, weight=1)

        self.card_view = ctk.CTkScrollableFrame(mid, corner_radius=14, fg_color="#12141a", scrollbar_button_color="#222631", scrollbar_button_hover_color="#2f3545")
        self.card_view.grid(row=0, column=0, sticky="nsew")

        pbar = ctk.CTkFrame(mid, fg_color="transparent")
        pbar.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.lbl_page = ctk.CTkLabel(pbar, text="Page 1", font=ctk.CTkFont(size=11, weight="bold"), text_color=PALETTE["badge_text"])
        self.lbl_page.pack(side="left", padx=8)

        ctk.CTkButton(pbar, text="Next Page ❯", width=95, height=30, corner_radius=8, fg_color="#1f2330", hover_color="#2c3245", font=ctk.CTkFont(size=11, weight="bold"), command=self.next_page).pack(side="right")

        inspect = ctk.CTkFrame(self.tab_browse, corner_radius=16, fg_color=PALETTE["sidebar"], border_color=PALETTE["card_border"], border_width=1)
        inspect.grid(row=1, column=1, sticky="nsew")
        inspect.grid_columnconfigure(0, weight=1)
        inspect.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(inspect, text="Project Overview", font=ctk.CTkFont(size=16, weight="bold"), text_color=PALETTE["text"]).grid(row=0, column=0, sticky="w", padx=16, pady=(16, 6))

        self.hero_img = ctk.CTkLabel(inspect, text="", image=self.ph_hero)
        self.hero_img.grid(row=1, column=0, pady=(2, 6))

        self.hero_title = ctk.CTkLabel(inspect, text="Select a mod to inspect", font=ctk.CTkFont(size=14, weight="bold"), text_color=PALETTE["text"], wraplength=310, justify="center")
        self.hero_title.grid(row=2, column=0, padx=14, pady=(0, 4))

        self.hero_meta = ctk.CTkLabel(inspect, text="Inspect any mod card to review details.", font=ctk.CTkFont(size=11), text_color=PALETTE["subtext"], wraplength=310, justify="left")
        self.hero_meta.grid(row=3, column=0, sticky="n", padx=14, pady=(0, 8))

        sbox = ctk.CTkFrame(inspect, fg_color="transparent")
        sbox.grid(row=4, column=0, sticky="nsew", padx=14, pady=(0, 8))
        sbox.grid_columnconfigure(0, weight=1)

        self.lbl_status = ctk.CTkLabel(sbox, text="Ready", font=ctk.CTkFont(size=11, weight="bold"), text_color=PALETTE["badge_text"], anchor="w")
        self.lbl_status.pack(fill="x", pady=(0, 2))

        self.console = ctk.CTkTextbox(sbox, corner_radius=10, fg_color=PALETTE["console"], text_color=PALETTE["green"], font=ctk.CTkFont(family="Consolas", size=10), border_color=PALETTE["card_border"], border_width=1)
        self.console.pack(fill="both", expand=True)

        self.btn_download = ctk.CTkButton(inspect, text="⚡ Auto-Install to Game", height=42, corner_radius=12, fg_color=PALETTE["green"], hover_color=PALETTE["green_hover"], text_color="#000000", font=ctk.CTkFont(size=13, weight="bold"), state="disabled", command=self.download_selected)
        self.btn_download.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 16))

    def init_installed_tab(self):
        self.tab_installed.grid_columnconfigure(0, weight=1)
        self.tab_installed.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self.tab_installed, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(4, 10))

        self.lbl_installed = ctk.CTkLabel(bar, text="Installed Mods: Ready", font=ctk.CTkFont(size=15, weight="bold"), text_color=PALETTE["text"])
        self.lbl_installed.pack(side="left")

        ctk.CTkButton(bar, text="🔄 Refresh", width=90, height=32, corner_radius=8, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", font=ctk.CTkFont(size=11, weight="bold"), command=self.refresh_installed).pack(side="right")

        self.installed_view = ctk.CTkScrollableFrame(self.tab_installed, corner_radius=14, fg_color="#12141a")
        self.installed_view.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)

    def init_settings_tab(self):
        self.tab_settings.grid_columnconfigure(0, weight=1)

        box = ctk.CTkFrame(self.tab_settings, corner_radius=14, fg_color=PALETTE["card"], border_color=PALETTE["card_border"], border_width=1)
        box.pack(fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(box, text="Configuration", font=ctk.CTkFont(size=18, weight="bold"), text_color=PALETTE["text"]).pack(anchor="w", padx=20, pady=(20, 10))

        ctk.CTkLabel(box, text="Download Directory:", font=ctk.CTkFont(size=12, weight="bold"), text_color=PALETTE["badge_text"]).pack(anchor="w", padx=20, pady=(6, 2))
        f_dl = ctk.CTkFrame(box, fg_color="transparent")
        f_dl.pack(fill="x", padx=20, pady=(0, 10))

        self.dl_dir_entry = ctk.CTkEntry(f_dl, corner_radius=8, height=34, fg_color="#14161d", border_color=PALETTE["card_border"])
        self.dl_dir_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.dl_dir_entry.insert(0, str(self.cfg.get("download_dir", "")))

        ctk.CTkButton(f_dl, text="Change", width=70, height=34, corner_radius=8, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", command=self.browse_dl_dir).pack(side="right")

        ctk.CTkLabel(box, text="Maintenance:", font=ctk.CTkFont(size=12, weight="bold"), text_color=PALETTE["badge_text"]).pack(anchor="w", padx=20, pady=(10, 2))
        ctk.CTkButton(box, text="🧹 Clear Local SteamCMD Data", width=220, height=34, corner_radius=8, fg_color="#334155", hover_color="#475569", command=self.wipe_cache).pack(anchor="w", padx=20, pady=(0, 20))

    def browse_game_dir(self):
        path = filedialog.askdirectory(title="Select Game Directory")
        if path:
            self.game_dir_entry.delete(0, "end")
            self.game_dir_entry.insert(0, os.path.abspath(path))
            self.sync_settings()

    def browse_dl_dir(self):
        path = filedialog.askdirectory(title="Select Download Folder")
        if path:
            self.dl_dir_entry.delete(0, "end")
            self.dl_dir_entry.insert(0, os.path.abspath(path))
            self.cfg["download_dir"] = os.path.abspath(path)
            self.save_cfg()

    def open_mods_dir(self):
        g = self.game_dir_entry.get().strip()
        m = os.path.join(g, "Mods")
        target = m if os.path.exists(m) else (g if os.path.exists(g) else self.cfg["download_dir"])
        if os.path.exists(target):
            os.startfile(target)

    def wipe_cache(self):
        if messagebox.askyesno("Confirm", "Purge cached SteamCMD binary and temporary files?"):
            shutil.rmtree(STEAMCMD_PATH, ignore_errors=True)
            os.makedirs(STEAMCMD_PATH, exist_ok=True)
            messagebox.showinfo("Done", "Cache cleared.")

    def sync_settings(self):
        self.cfg.update({
            "game_name": sanitize_filename(self.game_name_entry.get()),
            "appid": re.sub(r'\D', '', self.appid_entry.get()),
            "game_dir": self.game_dir_entry.get().strip(),
            "auto_install": bool(self.auto_install_sw.get()),
            "sort_mode": self.sort_box.get()
        })
        self.save_cfg()

    def search_game(self):
        q = self.game_name_entry.get().strip()
        if not q:
            return

        def _task():
            try:
                res = session.get(STEAM_STORE_SEARCH, params={"term": q, "l": "english", "cc": "US"}, timeout=6).json().get("items", [])
                if res:
                    opts = [f"{sanitize_filename(i['name'])} (ID: {i['id']})" for i in res if str(i.get('id', '')).isdigit()]
                    if opts:
                        self.after(0, lambda: self._apply_game(opts, res[0]["id"]))
            except Exception as e:
                self.log(f"[ERROR] Game lookup failed: {e}")

        threading.Thread(target=_task, daemon=True).start()

    def _apply_game(self, opts, default_id):
        self.game_drop.configure(values=opts)
        self.game_drop.set(opts[0])
        self.appid_entry.delete(0, "end")
        self.appid_entry.insert(0, str(default_id))
        self.sync_settings()

    def on_game_picked(self, choice):
        if "ID: " in choice:
            raw_id = choice.split("ID: ")[-1].replace(")", "").strip()
            if raw_id.isdigit():
                self.appid_entry.delete(0, "end")
                self.appid_entry.insert(0, raw_id)
                self.sync_settings()

    def next_page(self):
        self.page += 1
        self.run_search(reset=False)

    def run_search(self, reset=True):
        if reset:
            self.page = 1
        self.lbl_page.configure(text=f"Page {self.page}")
        self.sync_settings()
        threading.Thread(target=self._search_pipeline, daemon=True).start()

    def _search_pipeline(self):
        aid = re.sub(r'\D', '', self.appid_entry.get())
        kw = self.mod_search.get().strip()
        sort_key = SORT_MODES.get(self.sort_box.get(), "totaluniquesubscribers")

        if not aid:
            self.log("[ERROR] Valid numeric App ID is required.")
            return

        self.after(0, self._clear_cards)

        try:
            params = {"appid": aid, "browsesort": sort_key, "section": "readytouseitems", "p": self.page}
            if kw:
                params["searchtext"] = kw

            page_data = session.get(STEAM_BROWSE, params=params, timeout=8).text
            raw_ids = re.findall(r'href="https://steamcommunity\.com/sharedfiles/filedetails/\?id=(\d+)"', page_data)

            ids = list(dict.fromkeys(raw_ids))[:25]
            if not ids:
                return

            payload = {"itemcount": len(ids)}
            for idx, item_id in enumerate(ids):
                payload[f"publishedfileids[{idx}]"] = item_id

            mods = session.post(STEAM_DETAILS, data=payload, timeout=8).json().get("response", {}).get("publishedfiledetails", [])
            valid = [m for m in mods if m.get("result") == 1]
            self.after(0, lambda: self._populate_cards(valid))
        except Exception as e:
            self.log(f"[ERROR] Query failed: {e}")

    def _clear_cards(self):
        for w in self.card_view.winfo_children():
            w.destroy()

    def _populate_cards(self, mods):
        for m in mods:
            self.create_card(m)

    def create_card(self, mod):
        title = html.unescape(str(mod.get("title", "Untitled")))
        mid = str(mod.get("publishedfileid", ""))
        img = mod.get("preview_url")
        subs = int(mod.get("subscriptions", 0))
        favs = int(mod.get("favorited", 0))
        size_mb = round(int(mod.get("file_size", 0)) / (1024 * 1024), 1)

        disp_title = (title[:44] + "...") if len(title) > 44 else title

        card = ctk.CTkFrame(self.card_view, corner_radius=12, fg_color=PALETTE["card"], border_color=PALETTE["card_border"], border_width=1)
        card.pack(fill="x", pady=4, padx=4)
        card.grid_columnconfigure(1, weight=1)

        lbl_img = ctk.CTkLabel(card, text="", image=self.ph_card)
        lbl_img.grid(row=0, column=0, rowspan=2, padx=(12, 12), pady=10)

        if img and img.startswith("http"):
            self.load_img(img, lbl_img, (76, 76))

        ctk.CTkLabel(card, text=disp_title, font=ctk.CTkFont(size=13, weight="bold"), text_color=PALETTE["text"], anchor="w").grid(row=0, column=1, sticky="w", pady=(10, 0))

        info = f"👥 {subs:,} Subs   |   ⭐ {favs:,}   |   ID: {mid}"
        if size_mb > 0:
            info += f"   |   📦 {size_mb} MB"

        ctk.CTkLabel(card, text=info, font=ctk.CTkFont(size=11), text_color=PALETTE["badge_text"], anchor="w").grid(row=1, column=1, sticky="w", pady=(0, 10))
        ctk.CTkButton(card, text="Inspect", width=80, height=32, corner_radius=8, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", font=ctk.CTkFont(size=11, weight="bold"), command=lambda: self.inspect(mod)).grid(row=0, column=2, rowspan=2, padx=14, pady=10)

    def load_img(self, url, widget, size):
        key = f"{url}_{size[0]}"
        if key in self.img_cache:
            widget.configure(image=self.img_cache[key])
            return

        def _work():
            try:
                res = session.get(url, timeout=5)
                if res.status_code == 200:
                    rendered = round_corners(res.content, size)
                    ctk_img = ctk.CTkImage(light_image=rendered, dark_image=rendered, size=size)
                    self.img_cache[key] = ctk_img
                    self.after(0, lambda: widget.configure(image=ctk_img))
            except Exception:
                pass

        pool.submit(_work)

    def fetch_direct_id(self):
        raw = self.direct_entry.get().strip()
        match = re.search(r'id=(\d+)', raw)
        mid = match.group(1) if match else raw
        if not mid.isdigit():
            self.log("[ERROR] Invalid Workshop link or numerical ID.")
            return

        def _work():
            try:
                data = session.post(STEAM_DETAILS, data={"itemcount": 1, "publishedfileids[0]": mid}, timeout=6).json()
                items = data.get("response", {}).get("publishedfiledetails", [{}])
                if items and items[0].get("result") == 1:
                    self.after(0, lambda: self.inspect(items[0]))
                else:
                    self.log(f"[ERROR] Item {mid} not found on Steam.")
            except Exception as e:
                self.log(f"[ERROR] {e}")

        threading.Thread(target=_work, daemon=True).start()

    def inspect(self, mod):
        self.active_mod = mod
        mid = str(mod.get("publishedfileid", ""))
        title = html.unescape(str(mod.get("title", "Untitled")))
        img = mod.get("preview_url")
        subs = int(mod.get("subscriptions", 0))
        favs = int(mod.get("favorited", 0))
        size_mb = round(int(mod.get("file_size", 0)) / (1024 * 1024), 2)
        desc = re.sub(r'\[.*?\]', '', mod.get("description", "No description provided.")).strip()
        short_desc = (desc[:220] + "...") if len(desc) > 220 else desc

        self.hero_title.configure(text=title)
        self.hero_meta.configure(text=f"• ID: {mid}\n• Subscribers: {subs:,}\n• Favorites: {favs:,}\n• Size: {size_mb} MB\n\n{short_desc}")
        self.btn_download.configure(state="normal")
        self.lbl_status.configure(text=f"Ready: {title[:26]}")

        if img and img.startswith("http"):
            self.load_img(img, self.hero_img, (120, 120))

    def refresh_installed(self):
        for w in self.installed_view.winfo_children():
            w.destroy()

        mods_dir = os.path.join(self.game_dir_entry.get().strip(), "Mods")
        if not os.path.exists(mods_dir):
            self.lbl_installed.configure(text="No 'Mods' folder found in target path.")
            return

        entries = [os.path.join(mods_dir, d) for d in os.listdir(mods_dir) if os.path.isdir(os.path.join(mods_dir, d))]
        self.lbl_installed.configure(text=f"Installed ({len(entries)}) in {mods_dir}")

        for folder in entries:
            name = os.path.basename(folder)
            size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fns in os.walk(folder) for f in fns if os.path.isfile(os.path.join(dp, f)))
            size_mb = round(size / (1024 * 1024), 2)

            card = ctk.CTkFrame(self.installed_view, corner_radius=10, fg_color=PALETTE["card"], border_color=PALETTE["card_border"], border_width=1)
            card.pack(fill="x", pady=4, padx=4)
            card.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(card, text=f"📦 {name}", font=ctk.CTkFont(size=13, weight="bold"), text_color=PALETTE["text"], anchor="w").grid(row=0, column=0, sticky="w", padx=14, pady=(8, 2))
            ctk.CTkLabel(card, text=f"Size: {size_mb} MB  |  Path: {folder}", font=ctk.CTkFont(size=10), text_color=PALETTE["badge_text"], anchor="w").grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))

            box = ctk.CTkFrame(card, fg_color="transparent")
            box.grid(row=0, column=1, rowspan=2, padx=14, pady=8)

            ctk.CTkButton(box, text="Open", width=70, height=28, corner_radius=6, fg_color=PALETTE["badge_bg"], hover_color="#2f3545", command=lambda p=folder: os.startfile(p) if os.path.exists(p) else None).pack(side="left", padx=4)
            ctk.CTkButton(box, text="Delete", width=65, height=28, corner_radius=6, fg_color="#ef4444", hover_color="#dc2626", text_color="#ffffff", command=lambda p=folder: self._delete_mod(p)).pack(side="left", padx=4)

    def _delete_mod(self, path):
        mods_dir = os.path.join(self.game_dir_entry.get().strip(), "Mods")
        if not is_safe_path(mods_dir, path):
            self.log("[SECURITY] Blocked deletion attempt outside game Mods directory.")
            return

        if messagebox.askyesno("Delete", f"Remove '{os.path.basename(path)}'?"):
            shutil.rmtree(path, ignore_errors=True)
            self.refresh_installed()

    def bootstrap_steamcmd(self):
        exe = os.path.join(STEAMCMD_PATH, "steamcmd.exe")
        if not os.path.exists(exe):
            self.log("[INFO] Setting up local SteamCMD binary...")
            archive = os.path.join(STEAMCMD_PATH, "temp.zip")
            res = session.get(STEAMCMD_URL, timeout=20)
            with open(archive, "wb") as f:
                f.write(res.content)
            
            with zipfile.ZipFile(archive, "r") as z:
                for member in z.infolist():
                    target_file = os.path.abspath(os.path.join(STEAMCMD_PATH, member.filename))
                    if is_safe_path(STEAMCMD_PATH, target_file):
                        z.extract(member, STEAMCMD_PATH)
            
            if os.path.exists(archive):
                os.remove(archive)
        return exe

    def download_selected(self):
        threading.Thread(target=self._exec_download, daemon=True).start()

    def _exec_download(self):
        if not self.active_mod:
            return

        raw_mid = str(self.active_mod.get("publishedfileid", ""))
        mid = re.sub(r'\D', '', raw_mid)
        raw_aid = self.appid_entry.get().strip()
        aid = re.sub(r'\D', '', raw_aid)

        if not mid or not aid:
            self.log("[ERROR] Invalid App ID or Workshop ID.")
            return

        title = sanitize_filename(self.active_mod.get("title", f"Mod_{mid}"))

        self.after(0, lambda: self.btn_download.configure(state="disabled"))
        self.after(0, lambda: self.lbl_status.configure(text=f"Pulling {mid}..."))
        self.log(f"\n[DOWNLOAD] {title} ({mid})")

        try:
            exe = self.bootstrap_steamcmd()
            proc = subprocess.Popen(
                [exe, "+login", "anonymous", "+workshop_download_item", aid, mid, "+quit"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, universal_newlines=True
            )

            for line in proc.stdout:
                msg = line.strip()
                if msg:
                    self.log(msg)

            proc.wait()
            content = os.path.join(STEAMCMD_PATH, "steamapps", "workshop", "content", aid, mid)

            if os.path.exists(content) and os.listdir(content):
                target_backup = os.path.join(self.cfg.get("download_dir", DEFAULTS["download_dir"]), f"{title}_{mid}")
                shutil.copytree(content, target_backup, dirs_exist_ok=True)

                gdir = self.game_dir_entry.get().strip()
                if self.auto_install_sw.get() == 1 and os.path.exists(gdir):
                    gmods = os.path.join(gdir, "Mods")
                    os.makedirs(gmods, exist_ok=True)
                    dest = os.path.join(gmods, f"{title}_{mid}")
                    if is_safe_path(gmods, dest):
                        shutil.copytree(content, dest, dirs_exist_ok=True)
                        self.log(f"[SUCCESS] Installed to: {dest}")

                self.after(0, lambda: self.lbl_status.configure(text="Installed successfully!"))
                self.after(0, self.refresh_installed)
            else:
                self.log("[WARN] Steam returned no content. Publisher ownership verification may be active.")
        except Exception as e:
            self.log(f"[ERROR] Process failed: {e}")
        finally:
            self.after(0, lambda: self.btn_download.configure(state="normal"))

    def log(self, text):
        self.after(0, lambda: self._append_log(text))

    def _append_log(self, text):
        self.console.insert("end", text + "\n")
        self.console.see("end")


if __name__ == "__main__":
    app = WorkshopHub()
    app.mainloop()