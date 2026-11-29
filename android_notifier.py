import os
import time
import inspect
import asyncio
import webbrowser
import threading
import flet as ft

try:
    import flet_audio as fta
except Exception:
    fta = None

try:
    import flet_notifications as fn_mod
except Exception:
    fn_mod = None


class AndroidSystemNotifier:
    """محرك إشعارات ورنين المكالمات الواردة بنمط واتساب مع إيقاظ الشاشة والتوجيه الفوري"""

    def __init__(self, page: ft.Page, db):
        self.page = page
        self.db = db
        self.running = True
        self._ringing = False
        self._last_call_ts = 0.0
        self.sound_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.wav")
        if not os.path.exists(self.sound_path):
            self.sound_path = "notify.wav"
        self._notifier = self._init_plugin()
        self._url_launcher = self._init_launcher()

    def _init_launcher(self):
        if hasattr(ft, "UrlLauncher"):
            try:
                ul = ft.UrlLauncher()
                if hasattr(self.page, "services") and ul not in self.page.services:
                    self.page.services.append(ul)
                return ul
            except Exception:
                pass
        return None

    def _init_plugin(self):
        if not fn_mod:
            return None
        for cls_name in ("LocalNotifications", "Notifications", "FletNotifications"):
            cls = getattr(fn_mod, cls_name, None)
            if cls:
                try:
                    inst = cls()
                    if hasattr(self.page, "services") and inst not in self.page.services:
                        self.page.services.append(inst)
                    # ربط النقر على إشعار النظام لفتح الواجهة المعنية فوراً
                    if hasattr(inst, "on_click"):
                        inst.on_click = self._on_notification_clicked
                    elif hasattr(inst, "on_notification_response"):
                        inst.on_notification_response = self._on_notification_clicked
                    return inst
                except Exception:
                    pass
        return None

    def _on_notification_clicked(self, e=None):
        self._ringing = False
        pending_url = (self.db.get_setting("pending_call_url") or "").strip()
        pending_ts = float(self.db.get_setting("pending_call_ts") or 0)
        if pending_url and (time.time() - pending_ts) < 90:
            self.db.set_setting("pending_call_url", "")
            self._launch_call_direct(pending_url)
            return
        if self.page.route != "/dashboard":
            saved_u = (self.db.get_setting("saved_session_user") or "").strip()
            if saved_u:
                self.page.session.set("user", saved_u)
                self.page.session.set("role", self.db.get_setting("saved_session_role") or "member")
                self.page.session.set("phone", self.db.get_setting("saved_session_phone") or "")
                self.page.go("/dashboard")

    def _launch_call_direct(self, call_url: str):
        if not call_url:
            return
        if self._url_launcher is not None and hasattr(self._url_launcher, "launch_url"):
            try:
                res = self._url_launcher.launch_url(call_url)
                if inspect.isawaitable(res):
                    async def _r(c=res):
                        try:
                            await c
                        except Exception:
                            pass
                    self.page.run_task(_r)
                return
            except Exception:
                pass
        try:
            webbrowser.open(call_url)
        except Exception:
            pass

    async def _async_request_perm(self):
        if not self._notifier:
            return
        for m in ("request_permission", "request_permissions"):
            if hasattr(self._notifier, m):
                try:
                    res = getattr(self._notifier, m)()
                    if inspect.isawaitable(res):
                        await res
                except Exception:
                    pass

    def play_ringtone_once(self):
        async def _play():
            try:
                if fta and os.path.exists(self.sound_path) and hasattr(fta, "Audio") and hasattr(self.page, "services"):
                    for s in list(self.page.services):
                        if isinstance(s, fta.Audio):
                            try:
                                self.page.services.remove(s)
                            except Exception:
                                pass
                    player = fta.Audio(src=self.sound_path, autoplay=True, volume=1.0)
                    self.page.services.append(player)
                    self.page.update()
            except Exception:
                pass
        try:
            self.page.run_task(_play)
        except Exception:
            pass

    def show_whatsapp_call_screen(self, caller_name: str, is_video: bool, call_url: str, is_group: bool = False):
        self._ringing = True
        self.db.set_setting("pending_call_url", call_url)
        self.db.set_setting("pending_call_ts", str(time.time()))
        self.db.set_setting("pending_nav_target", "call")

        # إطلاق إشعار شاشة القفل بأعلى أولوية لإيقاظ الشاشة
        mode_ar = "مكالمة فيديو" if is_video else "مكالمة صوتية"
        grp_ar = "جماعية" if is_group else "واردة"
        self.show_system_notification(
            title=f"📞 {mode_ar} {grp_ar} من {caller_name}",
            body="اضغط للرد المباشر على المكالمة الآن 🟢",
            notif_id=9900,
            accent_color=ft.Colors.GREEN_800,
            is_call=True,
        )

        # حلقة رنين مستمرة كل 2.2 ثانية حتى الرد أو الرفض أو مرور 35 ثانية
        async def _ring_loop():
            start_t = time.time()
            while self._ringing and (time.time() - start_t) < 35:
                self.play_ringtone_once()
                await asyncio.sleep(2.2)
            self._ringing = False

        try:
            self.page.run_task(_ring_loop)
        except Exception:
            self.play_ringtone_once()

        # عرض شاشة اتصال كاملة بنمط واتساب فوق أي واجهة حالية
        async def _open_call_ui():
            try:
                def answer_call(e):
                    self._ringing = False
                    call_sheet.open = False
                    self.page.update()
                    self._launch_call_direct(call_url)

                def reject_call(e):
                    self._ringing = False
                    call_sheet.open = False
                    self.page.update()

                call_sheet = ft.AlertDialog(
                    modal=True,
                    bgcolor="#0B141A",
                    content=ft.Container(
                        width=300,
                        padding=18,
                        content=ft.Column(
                            [
                                ft.CircleAvatar(
                                    bgcolor="#00A884",
                                    radius=38,
                                    content=ft.Icon(ft.Icons.VIDEOCAM if is_video else ft.Icons.CALL, color=ft.Colors.WHITE, size=36),
                                ),
                                ft.Text(caller_name, size=22, weight="bold", color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER),
                                ft.Text(f"🔔 {mode_ar} {grp_ar} (فريق الملوك)...", size=14, color=ft.Colors.GREEN_300, weight="bold"),
                                ft.Container(height=12),
                                ft.Row(
                                    [
                                        ft.ElevatedButton(
                                            content=ft.Row([ft.Icon(ft.Icons.CALL_END, color=ft.Colors.WHITE), ft.Text("رفض", weight="bold", color=ft.Colors.WHITE)], spacing=6),
                                            bgcolor=ft.Colors.RED_700,
                                            height=48,
                                            expand=True,
                                            on_click=reject_call,
                                        ),
                                        ft.ElevatedButton(
                                            content=ft.Row([ft.Icon(ft.Icons.CALL, color=ft.Colors.WHITE), ft.Text("رد وقبول", weight="bold", color=ft.Colors.WHITE)], spacing=6),
                                            bgcolor="#00A884",
                                            height=48,
                                            expand=True,
                                            on_click=answer_call,
                                        ),
                                    ],
                                    spacing=14,
                                ),
                            ],
                            tight=True,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=10,
                        ),
                    ),
                )
                call_sheet.open = True
                if call_sheet not in self.page.overlay:
                    self.page.overlay.append(call_sheet)
                self.page.update()
            except Exception:
                pass

        try:
            self.page.run_task(_open_call_ui)
        except Exception:
            pass

    def show_system_notification(self, title: str, body: str, notif_id: int = 1001, accent_color=ft.Colors.AMBER_900, is_call: bool = False):
        clean_body = body.split("]\n", 1)[1] if (body.startswith("[DUR:") and "]\n" in body) else body

        if self._notifier:
            for fn_name in ("show_notification", "show", "send"):
                if hasattr(self._notifier, fn_name):
                    fn = getattr(self._notifier, fn_name)
                    try:
                        sig = inspect.signature(fn)
                        kw = {"id": notif_id, "title": f"⚽ فريق الملوك: {title}", "body": clean_body}
                        if "channel_id" in sig.parameters:
                            kw["channel_id"] = "almolouk_calls_urgent_v2" if is_call else "almolouk_urgent_v2"
                        if "channel_name" in sig.parameters:
                            kw["channel_name"] = "مكالمات وتنبيهات فريق الملوك"
                        if "importance" in sig.parameters:
                            kw["importance"] = "max"
                        if "priority" in sig.parameters:
                            kw["priority"] = "max" if is_call else "high"
                        if "play_sound" in sig.parameters:
                            kw["play_sound"] = True
                        if "enable_vibration" in sig.parameters:
                            kw["enable_vibration"] = True
                        if "full_screen_intent" in sig.parameters:
                            kw["full_screen_intent"] = is_call
                        res = fn(**kw)
                        if inspect.isawaitable(res):
                            async def _runner(coro=res):
                                try:
                                    await coro
                                except Exception:
                                    pass
                            self.page.run_task(_runner)
                        break
                    except Exception:
                        try:
                            res2 = fn(title=f"⚽ فريق الملوك: {title}", body=clean_body)
                            if inspect.isawaitable(res2):
                                async def _runner2(coro=res2):
                                    try:
                                        await coro
                                    except Exception:
                                        pass
                                self.page.run_task(_runner2)
                            break
                        except Exception:
                            pass

        if not is_call:
            self.play_ringtone_once()

        async def _show_banner():
            try:
                banner = ft.SnackBar(
                    bgcolor=accent_color,
                    duration=6000,
                    behavior=ft.SnackBarBehavior.FLOATING,
                    shape=ft.RoundedRectangleBorder(radius=14),
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color=ft.Colors.WHITE, size=24),
                            ft.Column(
                                [
                                    ft.Text(f"🔔 {title}", weight="bold", color=ft.Colors.WHITE, size=13),
                                    ft.Text(clean_body[:90], color=ft.Colors.WHITE, size=12),
                                ],
                                spacing=2,
                                expand=True,
                            ),
                        ],
                        spacing=10,
                    ),
                )
                banner.open = True
                if banner not in self.page.overlay:
                    self.page.overlay.append(banner)
                self.page.update()
            except Exception:
                pass

        if not is_call:
            try:
                self.page.run_task(_show_banner)
            except Exception:
                pass

    def start_background_listener(self):
        try:
            self.page.run_task(self._async_request_perm)
        except Exception:
            pass

        def poll_loop():
            time.sleep(1.0)
            while self.running:
                try:
                    cur_user = (self.page.session.get("user") or self.db.get_setting("saved_session_user") or self.db.get_setting("last_logged_user") or "").strip()

                    # 1. فحص قناة المكالمات المباشرة السريعة (live_calls) لإطلاق شاشة الرد والرنين فوراً
                    if hasattr(self.db, "pull_live_call_signal"):
                        sig = self.db.pull_live_call_signal()
                        if sig:
                            ts = float(sig.get("ts") or 0)
                            caller = str(sig.get("caller") or "").strip()
                            target = str(sig.get("target") or "").strip()
                            c_url = str(sig.get("url") or "").strip()
                            is_vid = (sig.get("mode") == "video")
                            is_grp = bool(sig.get("is_group", False))
                            if (time.time() - ts) < 45 and caller and caller != cur_user and ts > self._last_call_ts:
                                if is_grp or target == cur_user:
                                    self._last_call_ts = ts
                                    self.show_whatsapp_call_screen(caller, is_vid, c_url, is_group=is_grp)

                    # 2. فحص الإشعارات الإدارية
                    before_ids = {r[0] for r in self.db.get_notifications()}
                    added_notifs = self.db.pull_notifications_from_cloud()
                    if added_notifs > 0:
                        new_items = [r for r in self.db.get_notifications() if r[0] not in before_ids]
                        if new_items:
                            latest = new_items[0]
                            nid = str(latest[0])
                            if self.db.get_setting("last_seen_notif_id") != nid:
                                self.db.set_setting("last_seen_notif_id", nid)
                                raw_b = latest[2] or ""
                                clean_b = raw_b.split("]\n", 1)[1] if (raw_b.startswith("[DUR:") and "]\n" in raw_b) else raw_b
                                allowed = True
                                if clean_b.startswith("[TARGET:") and "]\n" in clean_b:
                                    t_hdr, clean_b = clean_b.split("]\n", 1)
                                    t_names = [x.strip() for x in t_hdr.replace("[TARGET:", "").split(",") if x.strip()]
                                    cur_role = (self.page.session.get("role") or self.db.get_setting("saved_session_role") or "").strip()
                                    if t_names and cur_role != "admin" and cur_user not in t_names:
                                        allowed = False
                                if allowed:
                                    self.db.set_setting("pending_nav_target", "notif")
                                    self.show_system_notification(
                                        title=latest[3] or latest[1] or "إشعار إداري جديد",
                                        body=clean_b,
                                        notif_id=int(latest[0]) + 1000,
                                        accent_color=ft.Colors.AMBER_900,
                                    )

                    # 3. فحص رسائل الدردشة النصية والصوتية والصور والملفات
                    added_chat = self.db.pull_chat_from_cloud()
                    if added_chat > 0:
                        msgs = self.db.get_chat_messages()
                        if msgs:
                            last = msgs[-1]
                            sig_c = f"{last.get('id', '')}:{last.get('timestamp', '')}:{last.get('sender', '')}"
                            sender = (last.get("sender") or "عضو").strip()
                            saved_sig = self.db.get_setting("last_seen_chat_sig") or ""
                            if sig_c != saved_sig:
                                self.db.set_setting("last_seen_chat_sig", sig_c)
                                if sender != cur_user:
                                    raw_content = last.get("content") or ""
                                    msg_type = last.get("msg_type") or "text"
                                    self.db.set_setting("pending_nav_target", "chat")

                                    if raw_content.startswith("[PRIV_CALL|") or raw_content.startswith("[GRP_CALL|"):
                                        pass  # تمت معالجتها عبر قناة live_calls الفورية
                                    elif raw_content.startswith("[IMG_B64]") or msg_type == "image":
                                        self.show_system_notification(
                                            title=f"📷 صورة جديدة من {sender}",
                                            body="اضغط لعرض الصورة في غرفة الدردشة",
                                            notif_id=9912,
                                            accent_color=ft.Colors.BLUE_800,
                                        )
                                    elif raw_content.startswith("[FILE_B64|"):
                                        self.show_system_notification(
                                            title=f"📎 ملف مرفق من {sender}",
                                            body="اضغط لتحميل الملف في غرفة الدردشة",
                                            notif_id=9915,
                                            accent_color=ft.Colors.TEAL_800,
                                        )
                                    elif msg_type == "audio":
                                        self.show_system_notification(
                                            title=f"🎙️ رسالة صوتية من {sender}",
                                            body="اضغط للاستماع إلى الرسالة الصوتية",
                                            notif_id=9913,
                                            accent_color=ft.Colors.CYAN_800,
                                        )
                                    else:
                                        self.show_system_notification(
                                            title=f"💬 رسالة جديدة من {sender}",
                                            body=raw_content,
                                            notif_id=9914,
                                            accent_color=ft.Colors.INDIGO_800,
                                        )
                except Exception:
                    pass
                time.sleep(1.2)

        threading.Thread(target=poll_loop, daemon=True).start()
