import os
import time
import inspect
import asyncio
import webbrowser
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
    """محرك إشعارات الخلفية وشاشة القفل والرنين بنمط WhatsApp"""

    def __init__(self, page: ft.Page, db):
        self.page = page
        self.db = db
        self.running = True
        self._ringing = False
        self._last_call_ts = 0.0
        self._channels_ready = False
        self.sound_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.wav")
        if not os.path.exists(self.sound_path):
            self.sound_path = "notify.wav"
        self._notifier = self._init_plugin()
        self._url_launcher = self._init_launcher()

    def _norm_ar(self, s: str) -> str:
        t = " ".join(str(s or "").strip().lower().split())
        for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
            t = t.replace(a, b)
        return t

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
        if not fn_mod or not hasattr(fn_mod, "Notifications"):
            return None
        try:
            inst = fn_mod.Notifications()
            if hasattr(self.page, "services") and inst not in self.page.services:
                self.page.services.append(inst)
            inst.on_tap = self._handle_notification_tap
            inst.on_action = self._handle_notification_action
            return inst
        except Exception:
            return None

    async def _setup_channels_and_permissions(self):
        if not self._notifier:
            return
        try:
            res = self._notifier.request_permissions(alert=True, sound=True, badge=True, critical=True)
            if inspect.isawaitable(res):
                await res
        except Exception:
            pass

        for perm_fn in ("request_full_screen_intent_permission", "request_exact_alarm_permission"):
            if hasattr(self._notifier, perm_fn):
                try:
                    r = getattr(self._notifier, perm_fn)()
                    if inspect.isawaitable(r):
                        await r
                except Exception:
                    pass

        if not self._channels_ready:
            self._channels_ready = True
            try:
                imp_max = getattr(fn_mod.AndroidImportance, "MAX", None)
                imp_low = getattr(fn_mod.AndroidImportance, "LOW", None)
                usage_ring = getattr(fn_mod.AndroidAudioAttributesUsage, "NOTIFICATION_RINGTONE", None)
                usage_notif = getattr(fn_mod.AndroidAudioAttributesUsage, "NOTIFICATION", None)

                ch_calls = fn_mod.NotificationChannel(
                    id="almolouk_calls_max_v3",
                    name="مكالمات فريق الملوك الواردة",
                    description="تنبيهات ورنين المكالمات الصوتية والمرئية على شاشة القفل",
                    importance=imp_max,
                    bypass_dnd=True,
                    play_sound=True,
                    enable_vibration=True,
                    show_badge=True,
                    enable_lights=True,
                    audio_attributes_usage=usage_ring,
                )
                ch_alerts = fn_mod.NotificationChannel(
                    id="almolouk_alerts_max_v3",
                    name="إشعارات ورسائل فريق الملوك",
                    description="إشعارات الإدارة ورسائل الدردشة الفورية",
                    importance=imp_max,
                    bypass_dnd=True,
                    play_sound=True,
                    enable_vibration=True,
                    show_badge=True,
                    enable_lights=True,
                    audio_attributes_usage=usage_notif,
                )
                ch_bg = fn_mod.NotificationChannel(
                    id="almolouk_bg_service_v3",
                    name="خدمة استقبال التنبيهات الفورية",
                    description="إبقاء الاتصال السحابي نشطاً لاستقبال المكالمات والإشعارات",
                    importance=imp_low,
                    play_sound=False,
                    enable_vibration=False,
                    show_badge=False,
                )
                for ch in (ch_calls, ch_alerts, ch_bg):
                    c_res = self._notifier.create_channel(ch)
                    if inspect.isawaitable(c_res):
                        await c_res

                # تشغيل خدمة الخلفية المستمرة لمنع نظام أندرويد من إيقاف المستمع عند إطفاء الشاشة
                if hasattr(self._notifier, "start_foreground_service"):
                    bg_opts = fn_mod.NotificationOptions(
                        android=fn_mod.AndroidOptions(
                            channel="almolouk_bg_service_v3",
                            ongoing=True,
                            silent=True,
                        )
                    )
                    fg_res = self._notifier.start_foreground_service(
                        id=7700,
                        title="⚽ فريق الملوك 2003",
                        body="متصل وجاهز لاستقبال المكالمات والإشعارات الفورية",
                        payload="route:chat",
                        options=bg_opts,
                    )
                    if inspect.isawaitable(fg_res):
                        await fg_res
            except Exception:
                pass

    def _route_after_tap(self, payload_str: str = ""):
        self._ringing = False
        p_txt = str(payload_str or "")
        if p_txt.startswith("call:"):
            c_url = p_txt.replace("call:", "", 1).strip()
            if c_url:
                self._launch_call_direct(c_url)
                return

        pending_url = (self.db.get_setting("pending_call_url") or "").strip()
        pending_ts = float(self.db.get_setting("pending_call_ts") or 0)
        if pending_url and (time.time() - pending_ts) < 90:
            self.db.set_setting("pending_call_url", "")
            self._launch_call_direct(pending_url)
            return

        if p_txt == "route:notif":
            self.db.set_setting("pending_nav_target", "notif")
        elif p_txt == "route:chat":
            self.db.set_setting("pending_nav_target", "chat")

        saved_u = (self.db.get_setting("saved_session_user") or "").strip()
        if saved_u:
            self.page.session.set("user", saved_u)
            self.page.session.set("role", self.db.get_setting("saved_session_role") or "member")
            self.page.session.set("phone", self.db.get_setting("saved_session_phone") or "")
            self.page.go("/dashboard")

    def _handle_notification_tap(self, e):
        payload = getattr(e, "payload", "") or ""
        self._route_after_tap(payload)

    def _handle_notification_action(self, e):
        self._ringing = False
        act_id = getattr(e, "action_id", "") or getattr(e, "id", "") or ""
        payload = getattr(e, "payload", "") or ""
        if act_id == "reject_call":
            self.db.set_setting("pending_call_url", "")
            try:
                res = self._notifier.cancel(9900)
                if inspect.isawaitable(res):
                    self.page.run_task(lambda c=res: c)
            except Exception:
                pass
            return
        self._route_after_tap(payload)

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

    def play_ringtone_once(self):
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

    async def show_system_notification_async(self, title: str, body: str, notif_id: int = 1001, accent_color=ft.Colors.AMBER_900, payload: str = "route:notif", is_call: bool = False):
        clean_body = body.split("]\n", 1)[1] if (body.startswith("[DUR:") and "]\n" in body) else body

        # 1. إطلاق إشعار أندرويد الأصيل (يظهر على شاشة القفل وفي الخلفية بصوت واهتزاز)
        if self._notifier:
            try:
                prio_max = getattr(fn_mod.AndroidPriority, "MAX", None)
                vis_pub = getattr(fn_mod.AndroidVisibility, "PUBLIC", None)
                cat_call = getattr(fn_mod.AndroidCategory, "CALL", None)
                cat_msg = getattr(fn_mod.AndroidCategory, "MESSAGE", None)

                android_opts = fn_mod.AndroidOptions(
                    channel="almolouk_calls_max_v3" if is_call else "almolouk_alerts_max_v3",
                    priority=prio_max,
                    visibility=vis_pub,
                    category=cat_call if is_call else cat_msg,
                    full_screen_intent=is_call,
                    auto_cancel=not is_call,
                    ongoing=is_call,
                    ticker=f"فريق الملوك: {title}",
                )
                opts = fn_mod.NotificationOptions(android=android_opts)

                actions = None
                if is_call:
                    actions = [
                        fn_mod.NotificationAction(
                            id="accept_call",
                            title="قبول ورد 🟢",
                            foreground=True,
                            cancel_notification=True,
                        ),
                        fn_mod.NotificationAction(
                            id="reject_call",
                            title="رفض 🔴",
                            destructive=True,
                            foreground=False,
                            cancel_notification=True,
                        ),
                    ]

                res = self._notifier.show(
                    id=notif_id,
                    title=f"⚽ فريق الملوك: {title}",
                    body=clean_body,
                    payload=payload,
                    actions=actions,
                    options=opts,
                )
                if inspect.isawaitable(res):
                    await res
            except Exception:
                try:
                    fb_opts = fn_mod.NotificationOptions(
                        android=fn_mod.AndroidOptions(
                            channel="almolouk_alerts_max_v3",
                            priority=getattr(fn_mod.AndroidPriority, "MAX", None),
                            visibility=getattr(fn_mod.AndroidVisibility, "PUBLIC", None),
                        )
                    )
                    res_fb = self._notifier.show(
                        id=notif_id,
                        title=f"⚽ فريق الملوك: {title}",
                        body=clean_body,
                        payload=payload,
                        options=fb_opts,
                    )
                    if inspect.isawaitable(res_fb):
                        await res_fb
                except Exception:
                    pass

        # 2. تشغيل نغمة التنبيه المسموعة
        if not is_call:
            self.play_ringtone_once()

        # 3. إظهار بطاقة تنبيه عائمة داخل التطبيق إذا كان مفتوحاً
        if not is_call:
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

    async def show_whatsapp_call_screen_async(self, caller_name: str, is_video: bool, call_url: str, is_group: bool = False):
        self._ringing = True
        self.db.set_setting("pending_call_url", call_url)
        self.db.set_setting("pending_call_ts", str(time.time()))
        self.db.set_setting("pending_nav_target", "call")

        mode_ar = "مكالمة فيديو" if is_video else "مكالمة صوتية"
        grp_ar = "جماعية" if is_group else "واردة"

        await self.show_system_notification_async(
            title=f"📞 {mode_ar} {grp_ar} من {caller_name}",
            body="اضغط (قبول ورد 🟢) للاتصال المباشر الآن",
            notif_id=9900,
            accent_color=ft.Colors.GREEN_800,
            payload=f"call:{call_url}",
            is_call=True,
        )

        # حلقة رنين متواصلة داخل التطبيق
        async def _ring_loop():
            start_t = time.time()
            while self._ringing and (time.time() - start_t) < 35:
                self.play_ringtone_once()
                await asyncio.sleep(2.2)
            self._ringing = False

        self.page.run_task(_ring_loop)

        # نافذة الاتصال الواردة بنمط WhatsApp داخل التطبيق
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
                            ft.Container(height=10),
                            ft.Row(
                                [
                                    ft.Button(
                                        content=ft.Row([ft.Icon(ft.Icons.CALL_END, color=ft.Colors.WHITE), ft.Text("رفض", weight="bold", color=ft.Colors.WHITE)], spacing=6),
                                        bgcolor=ft.Colors.RED_700,
                                        height=48,
                                        expand=True,
                                        on_click=reject_call,
                                    ),
                                    ft.Button(
                                        content=ft.Row([ft.Icon(ft.Icons.CALL, color=ft.Colors.WHITE), ft.Text("قبول ورد", weight="bold", color=ft.Colors.WHITE)], spacing=6),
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

    async def _async_poll_loop(self):
        await self._setup_channels_and_permissions()
        await asyncio.sleep(0.8)
        while self.running:
            try:
                cur_user = (
                    self.page.session.get("user")
                    or self.db.get_setting("saved_session_user")
                    or self.db.get_setting("last_logged_user")
                    or ""
                ).strip()

                # 1. فحص قناة المكالمات الفورية (live_calls) بالمعرف الفريد للمكالمة دون التأثر بفرق ساعة الهاتف
                if hasattr(self.db, "pull_live_call_signal"):
                    sig = await asyncio.to_thread(self.db.pull_live_call_signal)
                    if sig:
                        caller = str(sig.get("caller") or "").strip()
                        target = str(sig.get("target") or "").strip()
                        c_url = str(sig.get("url") or "").strip()
                        is_vid = (sig.get("mode") == "video")
                        is_grp = bool(sig.get("is_group", False))
                        last_handled_url = (self.db.get_setting("last_handled_call_url") or "").strip()
                        if c_url and c_url != last_handled_url and caller and self._norm_ar(caller) != self._norm_ar(cur_user):
                            if is_grp or self._norm_ar(target) == self._norm_ar(cur_user):
                                self.db.set_setting("last_handled_call_url", c_url)
                                await self.show_whatsapp_call_screen_async(caller, is_vid, c_url, is_group=is_grp)

                # 2. فحص الإشعارات الإدارية
                before_ids = {r[0] for r in self.db.get_notifications()}
                added_notifs = await asyncio.to_thread(self.db.pull_notifications_from_cloud)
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
                                await self.show_system_notification_async(
                                    title=latest[3] or latest[1] or "إشعار إداري جديد",
                                    body=clean_b,
                                    notif_id=int(latest[0]) + 1000,
                                    accent_color=ft.Colors.AMBER_900,
                                    payload="route:notif",
                                )

                # 3. فحص رسائل الدردشة والصوتيات والصور والملفات
                added_chat = await asyncio.to_thread(self.db.pull_chat_from_cloud)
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

                                if raw_content.startswith("[PRIV_CALL|"):
                                    parts = raw_content.split("|", 3)
                                    if len(parts) == 4:
                                        _, t_nm, c_md, c_u = parts
                                        c_u = c_u.rstrip("]")
                                        last_h = (self.db.get_setting("last_handled_call_url") or "").strip()
                                        if c_u and c_u != last_h and self._norm_ar(t_nm) == self._norm_ar(cur_user):
                                            self.db.set_setting("last_handled_call_url", c_u)
                                            await self.show_whatsapp_call_screen_async(sender, c_md == "video", c_u, is_group=False)
                                elif raw_content.startswith("[GRP_CALL|"):
                                    parts = raw_content.split("|", 2)
                                    c_md = parts[1] if len(parts) >= 2 else "video"
                                    c_u = (parts[2] if len(parts) == 3 else "").rstrip("]")
                                    last_h = (self.db.get_setting("last_handled_call_url") or "").strip()
                                    if c_u and c_u != last_h:
                                        self.db.set_setting("last_handled_call_url", c_u)
                                        await self.show_whatsapp_call_screen_async(sender, c_md == "video", c_u, is_group=True)
                                elif raw_content.startswith("[IMG_B64]") or msg_type == "image":
                                    await self.show_system_notification_async(
                                        title=f"📷 صورة جديدة من {sender}",
                                        body="اضغط لعرض الصورة في غرفة الدردشة",
                                        notif_id=9912,
                                        accent_color=ft.Colors.BLUE_800,
                                        payload="route:chat",
                                    )
                                elif raw_content.startswith("[FILE_B64|"):
                                    await self.show_system_notification_async(
                                        title=f"📎 ملف مرفق من {sender}",
                                        body="اضغط لتحميل الملف في غرفة الدردشة",
                                        notif_id=9915,
                                        accent_color=ft.Colors.TEAL_800,
                                        payload="route:chat",
                                    )
                                elif msg_type == "audio":
                                    await self.show_system_notification_async(
                                        title=f"🎙️ رسالة صوتية من {sender}",
                                        body="اضغط للاستماع إلى الرسالة الصوتية",
                                        notif_id=9913,
                                        accent_color=ft.Colors.CYAN_800,
                                        payload="route:chat",
                                    )
                                else:
                                    await self.show_system_notification_async(
                                        title=f"💬 رسالة جديدة من {sender}",
                                        body=raw_content,
                                        notif_id=9914,
                                        accent_color=ft.Colors.INDIGO_800,
                                        payload="route:chat",
                                    )
            except Exception:
                pass
            await asyncio.sleep(1.2)

    def start_background_listener(self):
        try:
            self.page.run_task(self._async_poll_loop)
        except Exception:
            pass
