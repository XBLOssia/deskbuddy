"""PyInstaller entry point for the Windows desktop application."""
import sys

def verify_bundle():
    # A read-only packaging check; it must not open the user's settings.
    import serial
    from astral import Observer
    from zoneinfo import ZoneInfo, available_timezones
    from deskbuddy.brightness_schedule import schedule_location
    from deskbuddy.idle_clock import clock_font
    from deskbuddy.paths import asset_root
    from deskbuddy.symbols import ROLES, motion_path, sprite_path
    from firmware.prism_test.setup_prism import open_prism_setup
    assert serial.Serial and Observer and open_prism_setup
    assert ZoneInfo('America/Chicago')
    assert {'America/Chicago', 'America/New_York', 'Europe/Oslo'} <= available_timezones()
    assert abs(schedule_location('America/Chicago').latitude - 41.85) < .001
    assert schedule_location('Minneapolis').zone == 'America/Chicago'
    assert (asset_root() / 'assets/pets/diogenes/appearance.json').is_file()
    for pack in ("diogenes", "robot"):
        assert all(sprite_path(role, pack).is_file() for role in ROLES)
        assert motion_path(pack).is_file()
    assert clock_font('bangers', 20).getname()[0] == 'Bangers'

def verify_ui():
    import tempfile
    from pathlib import Path
    import tkinter as tk
    from tkinter import ttk
    from types import SimpleNamespace
    from unittest.mock import patch
    from deskbuddy.app import App, LocalWatcherDialog, px
    from deskbuddy.codex_activity import ActivityScope
    from deskbuddy.codex_usage import UsageProbe
    from deskbuddy.model import load_state
    from deskbuddy.name_listener import NameAlertSettings
    from deskbuddy.schedule_settings import read_schedule
    from deskbuddy.symbols import exhausted_frame_ms
    with (tempfile.TemporaryDirectory(prefix='deskbuddy-exe-check-') as directory,
          patch('deskbuddy.app.UsageMonitor') as usage_monitor,
          patch('deskbuddy.app.NetworkMonitor') as network_monitor,
          patch('deskbuddy.app.LoadMonitor') as load_monitor):
        usage_monitor.return_value.snapshot = UsageProbe()
        network_monitor.return_value.internet = True
        load_monitor.return_value.flags = 0
        root = tk.Tk()
        root.withdraw()
        app = App(root, Path(directory) / 'state.json')
        root.geometry(f'{px(790)}x{px(400)}')
        root.deiconify()
        assert app.diagnostic_target == "desktop"
        app.tests_nav.invoke()
        root.update()
        shared = app.prism_previews[None]
        assert shared.winfo_viewable() and int(app.panel.grid_info()['column']) == 1
        root.geometry(f'{px(390)}x{px(320)}')
        root.update()
        assert int(app.panel.grid_info()['column']) == 0 and shared.size <= 146
        app.prisms_nav.invoke()
        app.display_nav.invoke()
        root.update()
        assert app.view_select.winfo_viewable() and int(app.panel.grid_info()['column']) == 0
        root.geometry(f'{px(790)}x{px(400)}')
        root.update()
        assert int(app.panel.grid_info()['column']) == 1
        assert app.prisms_nav.winfo_viewable()
        app.prisms_nav.invoke()
        assert app.active_section == 'prism'
        app.sources_nav.invoke()
        root.update()
        canvas = app.page.canvas
        for control in app.source_buttons.values():
            assert control.winfo_viewable()
            assert canvas.winfo_rooty() <= control.winfo_rooty()
            assert control.winfo_rooty() + control.winfo_height() <= canvas.winfo_rooty() + canvas.winfo_height()
        claude_project = Path(directory) / "claude-project"
        claude_project.mkdir()
        app.source_buttons['Claude Code'].invoke()
        claude_window = app.source_windows['Claude Code']
        claude_widgets = [widget for panel in claude_window.winfo_children()
                          for widget in panel.content.winfo_children()]
        watch = next(widget for widget in claude_widgets if isinstance(widget, ttk.Button)
                     and widget.cget('text') == 'Watch project…')
        with patch('deskbuddy.app.filedialog.askdirectory', return_value=str(claude_project)):
            watch.invoke()
        assert app.claude_receiver and app.claude_scope.project == str(claude_project)
        assert (claude_project / '.claude/settings.local.json').is_file()
        stop = next(widget for widget in claude_widgets if isinstance(widget, ttk.Button)
                    and widget.cget('text') == 'Remove hooks and stop watching')
        stop.invoke()
        assert app.claude_receiver is None and app.claude_scope.mode == 'off'
        claude_window.destroy()
        origin = app.source_buttons['ComfyUI']
        def set_watcher(button, port, previously_enabled):
            observed = []
            def set_dialog():
                dialog = next(w for w in root.winfo_children() if isinstance(w, LocalWatcherDialog))
                observed.append((dialog.enabled.get(), dialog.entry.instate(['disabled'])))
                dialog.enabled.set(port is not None)
                dialog.update_port()
                if port is not None:
                    dialog.port.set(str(port))
                dialog.ok()
            root.after(100, set_dialog)
            button.invoke()
            assert observed == [(previously_enabled, not previously_enabled)]

        app.service_button.invoke()
        services = app.service_window
        services.geometry(f"{px(390)}x{px(320)}")
        root.update()
        def service_widgets(w):
            for child in w.winfo_children():
                yield child
                yield from service_widgets(child)
        controls = list(service_widgets(services))
        combos = [w for w in controls if isinstance(w, ttk.Combobox)]
        assert len(combos) == 10 and combos[8].get() == "Silent"
        combos[2].set("Original robot")
        combos[9].focus_force()
        root.update()
        assert combos[9].winfo_rooty() + combos[9].winfo_height() <= services.winfo_rooty() + services.winfo_height()
        next(w for w in controls if isinstance(w, ttk.Button) and w.cget("text") == "Save").invoke()
        assert load_state(app.state_path).services.pets == {"comfyui": "robot"}
        with patch('deskbuddy.app.ComfyUIMonitor') as monitor:
            from deskbuddy.comfyui import QueueReport
            monitor.return_value.snapshot = QueueReport(False)
            set_watcher(origin, 8188, False)
            assert app.source_labels['ComfyUI'][1].cget('text') == 'Offline'
            assert app.model.connection_issue is None and app.model.service_badges == 0
            assert 'ComfyUI' not in app.health_text.cget('text')
            monitor.return_value.snapshot = QueueReport(True, 1, 2)
            app.render()
            assert app.source_labels['ComfyUI'][1].cget('text') == '1 running · 2 queued'
            assert shared.pet is None and shared.symbol_pack == "robot"
            lm_button = app.source_buttons['LM Studio']
            with patch('deskbuddy.app.LMStudioMonitor') as lm:
                lm.return_value.status = 'Offline'
                set_watcher(lm_button, 1234, False)
                assert app.source_labels['LM Studio'][1].cget('text') == 'Offline'
                assert app.model.comfyui_work and app.model.connection_issue is None
                monitor.return_value.snapshot = QueueReport(True)
                app.render()
                assert app.model.connection_issue is None and app.model.service_badges == 8
                assert shared.find_withtag("service_badge") and shared.pet is app.prism_pet
                app.model.services.modes["studio"] = "stay"
                app.render()
                assert app.model.connection_issue.prism_label == 'LM STUDIO OFFLINE'
                lm.return_value.status = 'Online'
                app.render()
                assert app.model.connection_issue is None
                assert app.source_labels['LM Studio'][1].cget('text') == 'Online'
            set_watcher(lm_button, None, True)
            assert app.source_labels['LM Studio'][1].cget('text') == 'Off'
            lm.return_value.close.assert_called_once()
            monitor.return_value.snapshot = QueueReport(False)
            app.render()
            assert app.model.connection_issue is None and app.model.service_badges == 0
            app.model.services.modes["comfyui"] = "stay"
            app.render()
            assert app.model.connection_issue.service == 'ComfyUI'
            set_watcher(origin, 0, True)
            monitor.return_value.close.assert_called_once()
            assert app.model.comfyui is None and app.model.connection_issue is None
            assert load_state(app.state_path).comfyui_port == 0
            assert app.source_labels['ComfyUI'][1].cget('text') == 'Off'
            set_watcher(origin, None, False)
            monitor.assert_called_once_with(8188)
        origin = app.source_buttons['Codex']
        origin.focus_force()
        root.update()
        origin.invoke()
        root.update()
        window = app.source_windows['Codex']
        window.destroy()
        root.update()
        assert root.focus_get() == origin
        origin.event_generate('<KeyRelease-F6>')
        root.update()
        assert app.queue_window is not None and app.queue_window.winfo_viewable()
        app.queue_window.destroy()
        app.overview_nav.invoke()
        app.prism_connection.invoke()
        assert app.active_section == 'prism'
        app.overview_nav.invoke()
        assert app.active_section == 'overview'
        root.withdraw()
        assert not app.clock_label.winfo_manager()
        app.start_button.invoke()
        assert app.model.timer.running and app.clock_label.winfo_manager() == 'grid'
        assert app.start_button.cget('text') == 'Pause'
        app.start_button.invoke()
        assert not app.model.timer.running and app.start_button.cget('text') == 'Resume'
        app.reset_button.invoke()
        assert not app.clock_label.winfo_manager()
        app.show_section('display')
        app.view_choice.set('Symbol')
        app.choose_view()
        assert shared.symbol_view

        def footer_text(canvas):
            return [canvas.itemcget(item, 'text') for item in canvas.find_withtag('prism_footer')]

        app.simulate('question')
        for section in app.sections:
            canvas = shared
            app.show_section(section)
            app.render()
            assert canvas.symbol_view
            assert footer_text(canvas) == ['INPUT TEST', '1 ALERT']
        app.clear_simulations()
        assert shared.symbol_view and shared._symbol_images
        app.open_compact()
        def floating_idle():
            app.compact_buddy.draw("idle")
            canvas = app.compact_buddy
            image = canvas.itemcget(canvas.find_all()[-1], "image")
            return canvas.tk.call(image, "data", "-format", "png")

        original = floating_idle()
        app.pet_choice.set(app.pet_entries["robot"])
        app.choose_pet()
        assert app.library.selected() == "robot" and floating_idle() != original
        app.view_choice.set('Character')
        app.choose_view()
        for section in app.sections:
            preview = shared
            app.show_section(section)
            app.render()
            assert preview.pet is None and not preview.symbol_view
            assert any(preview.type(item) == 'polygon' for item in preview.find_all())
            assert footer_text(preview) == ['IDLE']
        app.show_section('display')
        app.pet_choice.set(app.pet_entries["diogenes"])
        app.choose_pet()
        assert all(p.pet is app.prism_pet for p in app.prism_previews.values())
        app.view_choice.set('Symbol')
        app.choose_view()
        assert floating_idle() == original
        app.cycle_connection_test()
        assert app.compact_status.cget('text') == 'No internet connection'
        for buddy in (shared, app.compact_buddy):
            assert buddy.find_withtag('connection_icon')
        app.view_choice.set('Character')
        app.choose_view()
        app.cycle_connection_test()
        assert app.compact_status.cget('text') == 'Codex unavailable'
        for buddy in (shared, app.compact_buddy):
            assert buddy.find_withtag('connection_icon')
        app.cycle_connection_test()
        assert app.compact_status.cget('text') == 'Ready when you are'
        assert not app.compact_buddy.find_withtag('connection_icon')
        app.view_choice.set('Symbol')
        app.choose_view()
        for cpu, gpu in (("CPU", ""), ("CPU 1", ""), ("", "GPU"), ("CPU", "GPU"), ("", "")):
            app.cycle_load_test()
            for buddy in (shared, app.compact_buddy):
                for tag, expected in (("cpu_load", cpu), ("gpu_load", gpu)):
                    texts = [buddy.itemcget(i, "text") for i in buddy.find_withtag(tag) if buddy.type(i) == "text"]
                    assert texts == ([expected] if expected else [])
        app.name_alert()
        app.name_alert()
        app.simulate('approval')
        app.open_compact()
        assert app.alert_count.cget('text') == '2 pending alerts'
        assert app.compact_badge.cget('text').startswith('2 pending alerts')
        assert '×2' in app.compact_status.cget('text')
        app.compact_ack.invoke()
        assert app.alert_count.cget('text') == '1 pending alert'
        assert app.compact_badge.cget('text').startswith('1 pending alert')
        app.ack_button.invoke()
        assert app.alert_count.cget('text') == '0 pending alerts'
        assert app.compact_badge.cget('text').startswith('0 pending alerts')
        app.clear_simulations()
        app.cycle_usage_test()
        assert "8% remaining" in app.buddy_status.cget("text")
        assert "8% remaining" in app.compact_badge.cget("text")
        for buddy in (shared, app.compact_buddy):
            assert any(role == "low_idle" for role, _, _ in buddy._symbol_images)
        app.simulate("working")
        for buddy in (shared, app.compact_buddy):
            assert any(role == "low_working" for role, _, _ in buddy._symbol_images)
        app.view_choice.set("Character")
        app.choose_view()
        assert len(app.pet.frames("low_idle", px(216))) == 6
        for buddy in (shared, app.compact_buddy):
            working = buddy.pet.frames("low_working", buddy.unit(208 if buddy.prism else 216))[0]
            assert buddy.itemcget(buddy.find_all()[0], "image") == str(working)
        app.clear_simulations()
        app.view_choice.set("Symbol")
        app.choose_view()
        # These assertions verify the settled artwork selected by reduced motion.
        app.motion.set(False)
        app.change_motion()
        app.cycle_usage_test()
        app.cycle_usage_test()
        assert "Test · Codex out of usage" == app.compact_status.cget("text")
        last_frame = len(exhausted_frame_ms())
        assert any(role == "exhausted_idle" and frame == last_frame for role, _, frame in shared._symbol_images)
        app.view_choice.set("Character")
        app.choose_view()
        frames = app.prism_pet.frames("exhausted_idle", shared.unit(208))
        assert len(frames) == last_frame + 1 == 17
        assert shared.itemcget(shared.find_all()[0], "image") == str(frames[-1])
        app.cycle_usage_test()
        assert app.model.mood() == "recovery"
        assert app.compact_status.cget("text") == "Test · Codex usage restored"
        recovered = app.prism_pet.frames("exhausted", shared.unit(208))[0]
        assert shared.itemcget(shared.find_all()[0], "image") == str(recovered)
        app.cycle_usage_test()
        assert app.model.mood() == "idle"
        app.motion.set(True)
        app.change_motion()
        app.view_choice.set("Symbol")
        app.choose_view()
        now = [app.model.clock()]
        app.model.clock = lambda: now[0]
        app.simulate('question')
        app.demo_session.set('Writing')
        app.simulate('ready')
        assert app.compact_status.cget('text') == 'Reply ready'
        app.simulate('working')
        app.simulate('ready')
        app.simulate('working')
        now[0] += 15
        app.render()
        assert app.compact_status.cget('text') == 'Answer requested'
        for buddy in (shared, app.compact_buddy):
            badge = buddy.find_withtag('finished_replies')
            assert badge and all(buddy.type(item) != 'text' for item in badge)
            assert any(buddy.itemcget(item, 'fill') == '#50e171' for item in badge)
        x0, y0, x1, y1 = app.compact_buddy.bbox('finished_replies')
        app.open_reply_badge(SimpleNamespace(widget=app.compact_buddy, x=(x0+x1)//2, y=(y0+y1)//2))
        assert app.selected_queue_entry().in_badge
        assert app.queue_list.size() == 3
        app.queue_ack.invoke()
        assert app.queue_list.size() == 2
        assert app.model.attention().foreground.kind == 'input'
        app.simulate('approval')
        app.ack_button.invoke()
        assert app.model.attention().foreground.session_id == 'Writing'
        coding = next(i for i, entry in enumerate(app.queue_entries) if entry.test_session == 'Coding')
        app.select_queue_entry(coding)
        assert str(app.queue_ack.cget('state')) == 'disabled'
        app.queue_resolve.invoke()
        assert app.model.sessions['Coding'].status == 'working'
        assert app.model.sessions['Writing'].status == 'approval'
        app.compact_ack.invoke()
        assert app.foreground_key is None
        assert app.alert_title.cget('text') == 'Demo session still needs input'
        writing = next(i for i, entry in enumerate(app.queue_entries) if entry.test_session == 'Writing')
        app.select_queue_entry(writing)
        app.queue_resolve.invoke()
        assert len(app.model.attention().parked_replies) == 1
        assert app.model.counts() == (2, 0, 1)
        app.focus_badged_reply()
        app.queue_ack.invoke()
        assert app.queue_list.size() == 0
        app.model.codex_event('Stop', 'first-thread', 'first-turn')
        app.model.codex_event('Stop', 'second-thread', 'second-turn')
        now[0] += 15
        app.render()
        assert app.alert_count.cget('text') == '2 pending alerts'
        app.model.codex_event('ReplyRead', 'first-thread', 'first-turn')
        app.render()
        assert app.alert_count.cget('text') == '1 pending alert'
        assert app.compact_badge.cget('text').startswith('1 pending alert')
        assert app.queue_list.size() == 1 and app.queue_entries[0].notice_key == 'codex:second-thread:second-turn'
        app.queue_window.destroy()
        app.close_compact()
        app.model.clear_codex_activity()
        app.model.codex_event('QuestionOpened', 'watched-thread', 'question-call')
        app.open_compact()
        assert app.alert_title.cget('text') == 'Input needed'
        assert app.compact_status.cget('text') == 'Input needed'
        app.compact_ack.invoke()
        assert not app.model.queue()
        app.model.codex_event('QuestionOpened', 'watched-thread', 'another-call')
        now[0] += 600
        app.render()
        assert app.alert_title.cget('text') == 'Question pending'
        assert app.compact_buddy.find_withtag('finished_replies')
        app.open_alert_queue()
        app.select_queue_entry(0)
        assert app.selected_queue_entry().in_badge
        assert str(app.queue_resolve.cget('state')) == 'disabled'
        app.queue_ack.invoke()
        assert app.queue_list.size() == 0
        app.model.codex_event('ApprovalOpened', 'watched-thread', None)
        app.render()
        assert str(app.queue_ack.cget('state')) == 'disabled'
        assert str(app.compact_ack.cget('state')) == 'disabled'
        app.model.codex_event('ApprovalResolved', 'watched-thread', None)
        app.model.codex_event('QuestionResolved', 'watched-thread', 'question-call')
        app.render()
        assert app.queue_list.size() == 0
        assert app.compact_status.cget('text') != 'Input needed'
        app.queue_window.destroy()
        app.close_compact()
        app.open_prism_sleep()
        sleep_window = next(window for window in root.winfo_children()
                            if isinstance(window, tk.Toplevel) and window.title() == 'Layouts, clock & carousel')

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        with patch('deskbuddy.app.NameListener') as listener:
            assert app.microphone_status() == 'Microphone: Off'
            app.open_name_alerts()
            widgets = list(descendants(app.name_window))
            controls = {widget.cget('text'): widget for widget in widgets if isinstance(widget, ttk.Button)}
            name = next(widget for widget in widgets if type(widget) is ttk.Entry)
            controls['Start listening'].invoke()
            listener.assert_not_called()
            name.insert(0, 'Alex')
            controls['Save settings'].invoke()
            listener.assert_not_called()
            assert NameAlertSettings.read(app.name_path).name == 'Alex'
            assert str(controls['Pause'].cget('state')) == 'disabled'
            controls['Start listening'].invoke()
            listener.assert_called_once()
            assert listener.call_args.args[0].name == 'Alex'
            controls['Close'].invoke()
            listener.return_value.stop.assert_not_called()
            app.name_listener = None

        # Reclaim closed Tk dialogs on the UI thread before starting watcher threads.
        import gc
        gc.collect()
        with patch.dict('os.environ', {'CODEX_HOME': directory}), patch(
                'deskbuddy.app.recent_desktop_threads',
                return_value=[('first-thread', 'Renamed local conversation'), ('other-thread', 'Another conversation')]):
            app.open_codex_activity()
            activity_window = next(window for window in root.winfo_children()
                                   if isinstance(window, tk.Toplevel) and window.title() == 'Codex activity')
            widgets = list(descendants(activity_window))
            scope_picker, thread_picker = [widget for widget in widgets if isinstance(widget, ttk.Combobox)]
            save = next(widget for widget in widgets if isinstance(widget, ttk.Button) and widget.cget('text') == 'Save')
            assert thread_picker.instate(('disabled',))
            scope_picker.set('One thread')
            thread_picker.set('renamed')
            assert thread_picker.cget('values') == ('Renamed local conversation',)
            thread_picker.current(0)
            save.invoke()
            assert ActivityScope.read(app.activity_path).thread_id == 'first-thread'
            assert app.activity_receiver is not None
            app.activity_receiver.submit(('Stop', 'first-thread', 'one'))
            app.activity_receiver.submit(('Stop', 'outside-thread', 'two'))
            assert list(app.activity_receiver.drain()) == [('Stop', 'first-thread', 'one')]
            thread_picker.set('codex://settings/another')
            save.invoke()
            assert ActivityScope.read(app.activity_path).thread_id == 'first-thread'
            thread_picker.set('codex://threads/second-thread')
            save.invoke()
            assert ActivityScope.read(app.activity_path).thread_id == 'second-thread'
            assert thread_picker.get() == 'second-thread'
            scope_picker.set('Off')
            save.invoke()
            assert ActivityScope.read(app.activity_path).mode == 'off' and app.activity_receiver is None
            activity_window.destroy()

        widgets = list(descendants(sleep_window))
        default_display, idle_display, face, font_picker, hands, legend, date = [
            widget for widget in widgets if isinstance(widget, ttk.Combobox)]
        minutes = next(widget for widget in widgets if type(widget) is ttk.Entry)
        save_sleep = next(widget for widget in widgets if isinstance(widget, ttk.Button) and widget.cget('text') == 'Save')
        assert minutes.get() == '5' and idle_display.get() == 'Clock' and default_display.get() == 'Pet status'
        preview = next(widget for widget in widgets if isinstance(widget, tk.Canvas) and hasattr(widget, 'clock_photo'))
        assert preview.clock_photo.width() == preview.clock_photo.height() == preview.unit(240)
        from deskbuddy.idle_clock import ClockOptions
        app.draw_sample_clock(preview, ClockOptions(placement='main'), 'Working', False, False)
        assert footer_text(preview) == ['CODEX WORKING']
        app.draw_sample_clock(preview, ClockOptions(placement='overlay'), 'Input needed', False, False)
        assert footer_text(preview) == ['INPUT NEEDED', '1 ALERT']
        assert not preview.find_withtag('prism_clock') and not preview.find_withtag('finished_replies')
        app.draw_sample_clock(preview, ClockOptions(), 'Idle', True, False)
        assert not preview.find_all()
        assert font_picker.get() == 'Bangers'
        face.set('Analog')
        hands.set('Sword')
        legend.set('Dive markers')
        date.set('4:30')
        show_seconds = next(widget for widget in widgets if isinstance(widget, ttk.Checkbutton)
                            and widget.cget('text') == 'Show seconds')
        show_seconds.invoke()
        idle_display.set('Screen off')
        minutes.delete(0, 'end')
        minutes.insert(0, '0')
        save_sleep.invoke()
        assert sleep_window.winfo_exists() and not app.model.prism_idle_sleep
        minutes.delete(0, 'end')
        minutes.insert(0, '12')
        save_sleep.invoke()
        settings = load_state(app.state_path)
        assert settings.prism_idle_sleep and settings.prism_idle_minutes == 12
        assert settings.idle_clock.face == 'analog' and settings.idle_clock.hands == 'sword'
        assert settings.idle_clock.legend == 'dive' and settings.idle_clock.date == '4:30'
        assert settings.idle_clock.seconds
        app.open_prism_sleep()
        widgets = list(descendants(app.idle_display_window))
        default_display, idle_display = [w for w in widgets if isinstance(w, ttk.Combobox)][:2]
        clear = next(w for w in widgets if isinstance(w, ttk.Checkbutton) and
                     w.cget('text') == 'Transparent clock background')
        default_display.set('Clock over status icon (Symbol view)')
        root.after(200, root.quit)
        root.mainloop()
        assert clear.instate(('disabled',))
        next(w for w in widgets if isinstance(w, ttk.Combobox) and w.get() == 'Analog').set('Digital')
        root.after(200, root.quit)
        root.mainloop()
        assert not clear.instate(('disabled',))
        clear.invoke()
        idle_display.set('CPU + GPU')
        root.after(200, root.quit)
        root.mainloop()
        assert any(widget.find_withtag('prism_graph') for widget in widgets if isinstance(widget, tk.Canvas))
        next(w for w in widgets if isinstance(w, ttk.Button) and w.cget('text') == 'Save').invoke()
        settings = load_state(app.state_path)
        assert settings.idle_graph == 'split' and not settings.prism_idle_sleep
        options = settings.idle_clock
        assert options.placement == 'overlay' and options.transparent
        app.open_prism_sleep()
        widgets = list(descendants(app.idle_display_window))
        default_display = next(w for w in widgets if isinstance(w, ttk.Combobox))
        default_display.set('GPU + pet')
        root.after(200, root.quit)
        root.mainloop()
        assert any(widget.find_withtag('prism_graph') and footer_text(widget) == ['CODEX WORKING']
                   for widget in widgets if isinstance(widget, tk.Canvas))
        next(w for w in widgets if isinstance(w, ttk.Button) and w.cget('text') == 'Save').invoke()
        settings = load_state(app.state_path)
        assert settings.default_graph == 'gpu_pet' and settings.idle_graph == 'split'
        app.open_prism_sleep()
        carousel_window = app.idle_display_window
        widgets = list(descendants(carousel_window))
        default_display, idle_display = [w for w in widgets if isinstance(w, ttk.Combobox)][:2]
        from deskbuddy.carousel_editor import CarouselEditor
        editor = next(w for w in widgets if isinstance(w, CarouselEditor))
        editor.master.select(editor)
        original = default_display.get()
        editor.select()
        root.after(200, root.quit)
        root.mainloop()
        assert default_display.get() == original and original != "Carousel"
        editor.use.invoke()
        assert default_display.get() == "Carousel"
        idle_display.set('Keep default display')
        root.after(200, root.quit)
        root.mainloop()
        advance = next(w for w in widgets if isinstance(w, ttk.Button) and w.cget('text') == 'Next preview')
        assert advance.winfo_manager() == 'grid'
        advance.invoke()
        root.after(200, root.quit)
        root.mainloop()
        assert any(widget.find_withtag('prism_clock') for widget in widgets if isinstance(widget, tk.Canvas))
        advance.invoke()
        root.after(200, root.quit)
        root.mainloop()
        assert any(widget.find_withtag('prism_graph') for widget in widgets if isinstance(widget, tk.Canvas))
        editor.add("cpu")
        editor.duration.set("9")
        editor.move(-1)
        assert editor.options(True).views == ("idle", "main", "cpu", "split")
        assert editor.options(True).intervals == (15, 15, 9, 15)
        editor.remove()
        assert editor.options(True).views == ("idle", "main", "split")
        editor.duration.set("5")
        editor.apply_all()
        assert editor.options(True).intervals == (5, 5, 5)
        next(w for w in widgets if isinstance(w, ttk.Button) and w.cget('text') == 'Save').invoke()
        settings = load_state(app.state_path)
        assert settings.carousel.enabled and settings.keep_default_display and not settings.idle_graph
        assert settings.carousel.intervals == (5, 5, 5)
        assert settings.default_graph == 'gpu_pet'
        app.open_prism_setup()
        app.open_brightness_schedule()
        root.update()
        assert app.prism_setup and app.prism_setup.winfo_exists()
        schedule_window = next(window for window in root.winfo_children()
                               if isinstance(window, tk.Toplevel) and window.title() == 'Prism brightness schedule')
        widgets = list(descendants(schedule_window))
        mode, zone = [widget for widget in widgets if isinstance(widget, ttk.Combobox)]
        enable_schedule, custom = [widget for widget in widgets if isinstance(widget, ttk.Checkbutton)]
        save_schedule = next(widget for widget in widgets if isinstance(widget, ttk.Button) and widget.cget('text') == 'Save')
        assert zone.get() == 'UTC' and 'America/Chicago' in zone.cget('values')
        zone.set('EUROPE')
        assert len(zone.cget('values')) > 1
        assert all(item.startswith('Europe/') for item in zone.cget('values'))
        zone.set('new york')
        assert zone.cget('values') == ('America/New_York',)
        zone.focus_force()
        root.update()
        zone.event_generate('<Down>')
        root.update()
        popdown = zone.tk.call('ttk::combobox::PopdownWindow', str(zone))
        assert zone.tk.call('winfo', 'ismapped', popdown)
        zone.tk.call('event', 'generate', f'{popdown}.f.l', '<Return>')
        root.update()
        assert zone.get() == 'America/New_York'
        enable_schedule.invoke()
        save_schedule.invoke()
        assert read_schedule(app.schedule_path)['zone'] == 'America/New_York'
        mode.set('Sunrise / sunset')
        latitude, longitude = [widget for widget in widgets if type(widget) is ttk.Entry][-2:]
        assert latitude.instate(('readonly',)) and not custom.instate(('selected',))
        assert abs(float(latitude.get()) - 40.714) < .01
        zone.set('zulu point')
        assert zone.cget('values') == ('UTC',)
        zone.set('UTC')
        assert float(latitude.get()) == float(longitude.get()) == 0
        zone.set('chicago')
        zone.focus_force()
        root.update()
        zone.event_generate('<Return>')
        assert zone.get() == 'America/Chicago'
        assert abs(float(latitude.get()) - 41.85) < .001
        zone.set('minneapolis')
        assert zone.cget('values') == ('Minneapolis',)
        zone.event_generate('<Return>')
        assert zone.get() == 'Minneapolis'
        assert abs(float(latitude.get()) - 44.98) < .001
        save_schedule.invoke()
        saved = read_schedule(app.schedule_path)
        assert saved['mode'] == 'solar' and saved['zone'] == 'America/Chicago'
        assert saved['city'] == 'Minneapolis' and not saved['manual_coordinates']
        assert abs(saved['longitude'] - (-93.2638361)) < .000001
        custom.invoke()
        assert not latitude.instate(('readonly',))
        latitude.delete(0, 'end')
        latitude.insert(0, '45.1')
        custom.invoke()
        assert abs(float(latitude.get()) - 44.98) < .001
        custom.invoke()
        assert latitude.get() == '45.1'
        save_schedule.invoke()
        saved = read_schedule(app.schedule_path)
        assert saved['manual_coordinates'] and saved['latitude'] == 45.1
        schedule_window.destroy()
        app.open_brightness_schedule()
        reopened = next(window for window in root.winfo_children()
                        if isinstance(window, tk.Toplevel) and window.title() == 'Prism brightness schedule')
        mode, zone = [widget for widget in descendants(reopened) if isinstance(widget, ttk.Combobox)]
        assert mode.get() == 'Sunrise / sunset' and zone.get() == 'Minneapolis'
        latitude, longitude = [widget for widget in descendants(reopened) if type(widget) is ttk.Entry][-2:]
        assert latitude.get() == '45.1' and not latitude.instate(('readonly',))
        reopened.destroy()

        # Roster-only fixtures exercise the editor without opening a network link.
        from deskbuddy.prism_devices import PrismDevice, PRIMARY
        from deskbuddy.prism_settings import PrismSettings
        kitchen = "b" * 32
        app.prism_devices_store.write({
            PRIMARY: PrismDevice(PRIMARY, "Desk", Path(directory)),
            kitchen: PrismDevice(kitchen, "Kitchen", Path(directory) / "prisms" / kitchen),
        })
        app.prisms_nav.invoke()
        app.reload_prisms(kitchen)
        root.update()
        assert not app.prism_links
        assert set(app.prism_previews) == {PRIMARY, kitchen}
        def visible(widget, viewport):
            x = widget.winfo_rootx() - viewport.winfo_rootx()
            y = widget.winfo_rooty() - viewport.winfo_rooty()
            return (widget.winfo_viewable() and min(x, y) >= 0
                    and x + widget.winfo_width() <= viewport.winfo_width()
                    and y + widget.winfo_height() <= viewport.winfo_height())

        from deskbuddy.carousel import CarouselOptions
        saved_rotation = app.model.carousel
        app.model.carousel = CarouselOptions(True, ("main", "cpu_pet", "gpu_pet"), 60)
        app.prism_devices_store.set_display(PRIMARY, PrismSettings(default="split"))
        app.reload_prisms()
        root.deiconify()
        app.overview_nav.invoke()
        for width, height in ((1050, 630), (790, 400), (390, 320)):
            root.geometry(f"{px(width)}x{px(height)}")
            root.update()
            app.render()
            root.update()
            for control in (app.overview_nav, app.prisms_nav, app.sources_nav, app.alert_nav, app.settings_button):
                assert visible(control, root), control.cget("text")
            for control in (*app.prism_previews.values(), app.diagnostic_title):
                assert visible(control, app.page.canvas), (width, control)
            if width >= 790:
                assert visible(app.dismiss_button, app.page.canvas)
            assert app.tile_widgets[PRIMARY].layout.cget("text") == "CPU + GPU"
            assert app.tile_widgets[kitchen].layout.cget("text") == "Clock"
        app.next_slide.invoke()
        assert app.tile_widgets[kitchen].layout.cget("text") == "CPU + pet"
        assert app.playback[kitchen].rotation.index == 0
        assert app.tile_widgets[PRIMARY].layout.cget("text") == "CPU + GPU"
        app.clear_tests.invoke()
        assert app.tile_widgets[kitchen].layout.cget("text") == "Clock"
        app.name_alert()
        app.dismiss_button.focus_force()
        root.update()
        assert visible(app.dismiss_button, app.page.canvas), (
            root.focus_get(), app.dismiss_button.winfo_rooty() - app.page.canvas.winfo_rooty(),
            app.dismiss_button.winfo_height(), app.page.canvas.winfo_height(), app.page.canvas.yview())
        app.dismiss_button.event_generate("<KeyRelease-F6>")
        root.update()
        assert app.queue_window.winfo_viewable()
        app.queue_window.destroy()
        app.clear_simulations()
        app.model.carousel = saved_rotation
        app.prism_devices_store.set_display(PRIMARY, PrismSettings())
        app.reload_prisms()
        app.tile_widgets[PRIMARY].heading.invoke()
        assert app.selected_prism().id == PRIMARY
        app.tile_widgets[kitchen].heading.invoke()
        assert app.selected_prism().id == kitchen

        def room_editor():
            window = app.edit_prism_display()
            window.geometry("510x325")
            root.update()
            assert "Kitchen" in window.title()
            widgets = list(descendants(window))
            buttons = {w.cget("text"): w for w in widgets if isinstance(w, (ttk.Button, ttk.Checkbutton))}
            combos = [w for w in widgets if isinstance(w, ttk.Combobox)]
            entries = [w for w in widgets if type(w) is ttk.Entry]
            return window, buttons, combos, entries

        window, buttons, combos, entries = room_editor()
        combos[0].set("Symbol")
        combos[1].set("CPU only")
        combos[2].set("Screen off")
        buttons["Fixed brightness (%)"].invoke()
        entries[1].delete(0, "end")
        entries[1].insert(0, "101")
        buttons["Save"].invoke()
        assert window.winfo_exists() and not app.selected_prism().settings.saved()
        entries[1].delete(0, "end")
        entries[1].insert(0, "0")
        buttons["Save"].invoke()
        expected = PrismSettings(view="symbol", default="cpu", idle="blank", brightness=0)
        assert app.prism_devices_store.read()[kitchen].settings == expected
        assert app.prism_devices[PRIMARY].settings == PrismSettings()
        app.show_section("diagnostics")
        app.diagnostic_picker.current(app.diagnostic_ids.index(kitchen))
        app.diagnostic_picker.event_generate("<<ComboboxSelected>>")
        root.update()
        assert app.diagnostic_target == kitchen
        assert "Kitchen" in app.diagnostic_title.cget("text")
        assert app.prism_previews[kitchen].symbol_view
        app.name_alert()
        assert footer_text(app.prism_previews[kitchen]) == ["NAME TEST", "1 ALERT"]
        assert "NAME TEST" not in footer_text(app.prism_previews[PRIMARY])
        app.prism_devices_store.rename(kitchen, "Pantry")
        app.reload_prisms(kitchen)
        assert "Pantry" in app.tile_widgets[kitchen].heading.cget("text")
        assert app.diagnostic_target == kitchen and "Pantry" in app.diagnostic_picker.get()
        assert app.model.attention().foreground.simulated
        app.diagnostic_picker.current(app.diagnostic_ids.index("desktop"))
        app.diagnostic_picker.event_generate("<<ComboboxSelected>>")
        root.update()
        assert app.diagnostic_target == "desktop" and not app.model.attention().foreground
        app.prism_devices_store.rename(kitchen, "Kitchen")
        app.reload_prisms(kitchen)
        app.prisms_nav.invoke()
        window, buttons, combos, entries = room_editor()
        assert combos[0].get() == "Symbol" and entries[1].get() == "0"
        buttons["Use shared settings"].invoke()
        buttons["Cancel"].invoke()
        assert app.selected_prism().settings == expected
        window, buttons, combos, entries = room_editor()
        buttons["Use shared settings"].invoke()
        buttons["Save"].invoke()
        assert app.prism_devices_store.read()[kitchen].settings == PrismSettings()
        from deskbuddy.alert_rules import AlertRules, INTERRUPTS, Routing
        root.deiconify()
        root.update()

        def rules_window(shared=False):
            w = app.edit_alert_rules() if shared else app.edit_prism_routing()
            w.geometry("510x325")
            root.update()
            widgets = list(descendants(w))
            buttons = {c.cget("text"): c for c in widgets if isinstance(c, (ttk.Button, ttk.Checkbutton))}
            combos = [c for c in widgets if isinstance(c, ttk.Combobox)]
            assert buttons["Save"].winfo_viewable() and buttons["Cancel"].winfo_viewable()
            return w, buttons, combos

        window, buttons, combos = rules_window(True)
        minutes, seconds = [c for c in descendants(window) if isinstance(c, ttk.Spinbox)]
        assert (minutes.get(), seconds.get()) == ("10", "15")
        minutes.set("0")
        buttons["Save"].invoke()
        assert window.winfo_exists()
        minutes.set("3")
        seconds.set("20")
        buttons["None"].invoke()
        buttons["Save"].invoke()
        assert load_state(app.state_path).alert_rules == AlertRules(tuple(INTERRUPTS), (), 3, 20)
        window, buttons, combos = rules_window()
        assert "Kitchen" in window.title()
        buttons["Claude Code"].invoke()
        tabs = next(w for w in descendants(window) if isinstance(w, ttk.Notebook))
        tabs.select(1)
        assert combos[0].instate(("disabled",))
        minutes, seconds = [c for c in descendants(window) if isinstance(c, ttk.Spinbox)]
        assert minutes.instate(("disabled",)) and seconds.get() == "20"
        buttons["Follow shared alert rules"].invoke()
        minutes.set("7")
        buttons["Name + calendar"].invoke()
        combos[1].set("Pulse twice")
        buttons["Save"].invoke()
        expected = AlertRules(tuple(k for k in INTERRUPTS if k not in ("name", "calendar")), (("calendar", "twice"),), 7, 20)
        assert app.prism_devices_store.read()[kitchen].routing == Routing(("claude",), expected)
        assert app.prism_devices_store.read()[PRIMARY].routing == Routing()
        window, buttons, combos = rules_window()
        assert combos[1].get() == "Pulse twice"
        buttons["Mirror everything"].invoke()
        buttons["Cancel"].invoke()
        assert app.selected_prism().routing.rules == expected
        window, buttons, combos = rules_window()
        buttons["Mirror everything"].invoke()
        buttons["Save"].invoke()
        assert app.selected_prism().routing == Routing()
        app.test_selected_prism()
        assert app.active_section == "diagnostics" and app.diagnostic_target == kitchen
        app.close()

if __name__ == '__main__':
    if sys.argv[1:] == ['--verify-bundle']:
        verify_bundle()
    elif sys.argv[1:] == ['--verify-ui']:
        verify_ui()
    else:
        from deskbuddy.app import main
        main()
