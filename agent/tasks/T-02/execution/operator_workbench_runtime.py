"""Runs in a native Execute DAT. Credentials stay in Python memory only."""
import json
import math
import os
from pathlib import Path
import sys
import time

REPO = Path('D:/Agent/srp')
sys.path.insert(0, str(REPO / 'agent/modules'))
from touchdesigner.t01_telemetry_panel.t02_operator_bridge import OperatorBridge

ROOT = '/project1/T01_TelemetryPanel'
SHELL = ROOT + '/WorkbenchA'
bridge = OperatorBridge()
initialized = False
probe_root = None
handled = None
fixture = None
fixture_seq = 0
filter_kind = 'all'
last_ui_ns = 0
render_prime_frame = None
ready_written = False
pending_capture = None


def initialize():
    global initialized, probe_root, render_prime_frame
    initialized = True
    raw = os.environ.pop('SRP_T02_PAIRING', None)
    if raw:
        bridge.pair(json.loads(raw))
    directory = os.environ.pop('SRP_T02_UI_PROBE_ROOT', None)
    probe_root = Path(directory) if directory else None
    op(ROOT + '/Output/workbench_a_view').cook(force=True)
    render_prime_frame = absTime.frame


def finish_render_prime():
    global ready_written
    ui.refresh()
    op(ROOT + '/Output/workbench_a_view').cook(force=True)
    ready_written = True
    if probe_root:
        window = op('/perform')
        params = {p.name: {'value': str(p.eval()), 'menu_names': list(p.menuNames) if p.menuNames is not None else []} for p in window.pars()
                  if p.name.startswith('win') or 'monitor' in p.name.lower()}
        (probe_root / 'ui-ready.json').write_text(json.dumps(dict(ready=True, render_primed=True,
            prime_frame=render_prime_frame, ready_frame=absTime.frame, scope='COMPONENTS_AND_SOFTWARE_RENDER_PRIME_NOT_DESKTOP_ACCEPTANCE',
            build=str(app.build), project_name=project.name, project_folder=project.folder, window_parameters=params),
                                                           ensure_ascii=False, indent=2), encoding='utf-8')


def action(name):
    global filter_kind
    bridge.poll()
    view = bridge.view
    if name == 'manual_mark' and view.can_request and not view.abort_confirmation:
        bridge.submit('manual_mark')
    elif name == 'ask_abort' and view.can_request:
        view.ask_abort()
        op(SHELL + '/Logic/render').module.select_page('audit')
    elif name == 'confirm_abort':
        if view.confirm_abort():
            bridge.submit('abort')
    elif name == 'cancel_abort':
        view.cancel_abort()
    elif name == 'reconnect' and bridge.can_reconnect:
        bridge.reconnect()
    elif name.startswith('filter:'):
        filter_kind = name.split(':')[1]
    elif name.startswith('ack:'):
        view.acknowledge_alarm(name.split(':', 1)[1])
    render()


def status():
    view = bridge.view
    return dict(can_request=view.can_request, abort_confirmation=view.abort_confirmation,
                terminal=view.terminal, error=view.error, pending=view.pending,
                pair_info=view.pair_info, alarms=view.alarms, history=view.history,
                filter=filter_kind, fixture_active=fixture is not None)


def render():
    shell = op(SHELL)
    view = bridge.view
    for name in ('bookmark', 'circle_x'):
        wrapper = shell.op('Content/Header/Tools/' + name)
        enabled = view.can_request and not view.abort_confirmation
        op(wrapper.fetch('operator_button_path')).par.enable = enabled
        label = wrapper.op('operator_label')
        label.par.fontcolorr, label.par.fontcolorg, label.par.fontcolorb = ((.12, .25, .38) if enabled else (.43, .46, .5))
    if view.pending:
        label = '请求：等待Python结果'
    elif view.error:
        label = '请求：' + view.error
    elif view.terminal:
        label = '请求：Python会话已结束'
    elif view.can_request:
        label = '请求能力已核验 · 开发候选'
    else:
        label = '请求：未配对 · 控件禁用'
    shell.op('Content/Footer/link').par.text = label
    compact = shell.width < 960
    context = shell.op('Content/Context')
    values = {key: context.op(key + '/value').par.text.eval()
              for key in ('mode', 'schema', 'weather', 'position', 'segment', 'cue')}
    context.op('compact_metadata').par.text = (
        values['mode'] + ' · 协议 ' + values['schema'] + ' · ' + values['weather'] + ' · 位置 ' + values['position']
        + '\n' + values['segment'] + ' · ' + values['cue'])
    audit = shell.op('Content/Pages/audit')
    audit.op('confirmation').par.display = view.abort_confirmation
    confirming_compact = compact and view.abort_confirmation
    audit.op('filters').par.display = audit.op('notice').par.display = not confirming_compact
    helper = op(SHELL + '/Logic/t02_primitives').module
    confirmation = audit.op('confirmation')
    helper.bounds(confirmation, top=32 if compact else 102, height=78 if compact else 72)
    helper.bounds(confirmation.op('question'), width='=parent().width' if compact else '=parent().width - 300',
                  height=32 if compact else '=parent().height')
    for name in ('confirm', 'cancel'):
        cell = confirmation.op(name)
        cell.par.y.expr = 'parent().height - ' + str(36 if compact else 16) + ' - me.height'
        cell.par.h = 36 if compact else 40
    body = audit.op('operator_rows')
    top = (118 if compact else 182) if view.abort_confirmation else 102
    body.par.y.expr = 'parent().height - ' + str(top) + ' - me.height'
    body.par.h.expr = 'parent().height - ' + str(top + 2)
    audit.op('filters/reconnect').par.enable = bridge.can_reconnect and view.pending is None
    entries = []
    if filter_kind in ('all', 'alarm'):
        for alarm in reversed(view.alarms):
            entries.append(dict(kind='alarm', id=alarm['id'], acknowledged=alarm['acknowledged'],
                text=('当前' if alarm['active'] else '已恢复') + ' · ' + ('本机已确认' if alarm['acknowledged'] else '待确认') + ' · ' + alarm['detail']))
    if filter_kind in ('all', 'request'):
        for row in reversed(view.visible_history('request')):
            entries.append(dict(kind='request', text=row['text'] + '\n' + row['request_id']
                                 + ('\n原因：' + str(row['reason_code']) if row.get('reason_code') else '')))
    body.op('empty').par.display = not entries
    body.op('empty').par.text = '本次连接暂无记录。' if view.pair_info else '未配对：请求控件已禁用；本机告警仍可确认。'
    y = 0
    for i, entry in enumerate(entries):
        name = 'row_' + str(i)
        row = body.op(name)
        if row is None:
            row = helper.panel(body, name, height=70, background='neutral')
            helper.text(row, 'text', '', width='=parent().width - 144', wrap=True, size=16)
            acknowledge = helper.panel(row, 'ack', x='=parent().width - 132', top=8, width=112, height=38)
            node = helper.text(acknowledge, 'label', '本机确认', align='center', size=16)
            row.op('text').par.fontfile = node.par.fontfile = 'C:/Windows/Fonts/msyh.ttc'
            callback = row.create(panelexecuteDAT, 'ack_callback')
            helper.setp(callback, panels=node.path, panelvalue='lselect', offtoon=True)
            callback.text = 'def onOffToOn(panelValue):\n    op(' + repr(SHELL + '/Logic/operator_runtime') + ').module.action("ack:" + parent().fetch("alarm_id"))\n'
        row.par.y.expr = 'parent().height - ' + str(y) + ' - me.height'
        row.par.w.expr = 'parent().width - 14'
        row.op('text').par.text = entry['text']
        row.op('text').par.fontsize = 14 if compact else 16
        height = max(58 if compact else 70, math.ceil(row.op('text').evalTextSize()[1]) + 12)
        row.par.h = height
        row.op('ack').par.display = entry['kind'] == 'alarm'
        if entry['kind'] == 'alarm':
            row.op('ack').par.enable = not entry['acknowledged']
            row.op('ack/label').par.text = '已确认' if entry['acknowledged'] else '本机确认'
            row.store('alarm_id', entry['id'])
        y += height + 8
    for row in body.children:
        if row.name.startswith('row_') and int(row.name[4:]) >= len(entries):
            row.destroy()
    y = 0
    details = shell.op('Content/Pages/timing/details')
    for row in sorted((n for n in details.children if n.name.startswith('item_')), key=lambda n: int(n.name[5:])):
        row.par.h = max(36, math.ceil(max(row.op(key).evalTextSize()[1] for key in ('key', 'value'))) + 12)
        row.par.y.expr = 'parent().height - ' + str(y) + ' - me.height'
        y += row.height


def probe():
    global handled, fixture, pending_capture
    if pending_capture is not None:
        command, prime_frame = pending_capture
        if absTime.frame <= prime_frame:
            return
        pending_capture = None
        kind = 'finish_capture'
    else:
        path = probe_root / 'command.json'
        if not path.exists():
            return
        command = json.loads(path.read_text(encoding='utf-8'))
        if command['id'] == handled:
            return
        handled = command['id']
        kind = command['kind']
    extra = {}
    if kind == 'fixture':
        fixture = command['frame']
    elif kind == 'stop_fixture':
        fixture = None
    elif kind == 'invalid':
        op(ROOT + '/Sources/UdpTelemetryAdapter/udp_callbacks').module._adapter().ingest_datagram(b'not-json', time.monotonic_ns())
    elif kind == 'resize':
        op(SHELL).par.sizefromwindow = False
        op(SHELL).par.w, op(SHELL).par.h = command['width'], command['height']
    elif kind == 'show_audit':
        op(SHELL + '/Logic/render').module.select_page('audit')
    elif kind == 'show_page':
        op(SHELL + '/Logic/render').module.select_page(command['page'])
    elif kind == 'scroll':
        viewport = op(SHELL + '/Content/Pages/' + command['viewport'])
        viewport.panel.scrollv = command['position']
        extra['scroll_position'] = viewport.panel.scrollv.val
    elif kind == 'callback':
        name = command['action']
        if name in ('manual_mark', 'ask_abort'):
            wrapper = op(SHELL + '/Content/Header/Tools/' + ('bookmark' if name == 'manual_mark' else 'circle_x'))
            node = op(wrapper.fetch('operator_button_path'))
        elif name in ('confirm_abort', 'cancel_abort'):
            node = op(SHELL + '/Content/Pages/audit/confirmation/' + ('confirm' if name == 'confirm_abort' else 'cancel') + '/label')
        elif name in ('filter_all', 'filter_alarm', 'filter_request'):
            node = op(SHELL + '/Content/Pages/audit/filters/' + name.split('_', 1)[1] + '/label')
        elif name == 'reconnect':
            node = op(SHELL + '/Content/Pages/audit/filters/reconnect/label')
        elif name == 'ack_first':
            alarm = next(a for a in bridge.view.alarms if not a['acknowledged'])
            row = next(n for n in op(SHELL + '/Content/Pages/audit/operator_rows').children if n.fetch('alarm_id', None) == alarm['id'])
            op(row.path + '/ack_callback').module.onOffToOn(None)
            node = None
        else:
            raise ValueError('UNKNOWN_SYNTHETIC_UI_CALLBACK')
        if node is not None:
            op(node.fetch('t02_callback')).module.onOffToOn(None)
        extra['synthetic_ui_callback'] = True
    elif kind == 'inspect':
        extra['warnings'] = list(op(SHELL).warnings(recurse=True))
        selected = ('text', 'font', 'fontfile', 'fontalpha', 'opacity', 'enable', 'display', 'fontsize', 'type', 'w', 'h')
        extra['texts'] = {path: {p.name: str(p.eval()) for p in op(SHELL + '/' + path).pars() if p.name in selected}
                          for path in ('Content/Header/state', 'Content/Context/session/value', 'Content/Footer/link')}
        extra['component_size'] = [op(SHELL).width, op(SHELL).height]
        extra['audit_geometry'] = {path: dict(actual=[op(SHELL+'/'+path).x, op(SHELL+'/'+path).y,
            op(SHELL+'/'+path).width, op(SHELL+'/'+path).height],
            parameters={key:str(getattr(op(SHELL+'/'+path).par,key).eval()) for key in ('x','y','w','h','display')})
            for path in ('Content/Pages/audit','Content/Pages/audit/confirmation',
                         'Content/Pages/audit/confirmation/question','Content/Pages/audit/operator_rows')}
        token = bridge.client._token if bridge.client else None
        nodes = [op(SHELL)] + op(SHELL).findChildren()
        public = '\n'.join(str(node.storage) + '\n' + '\n'.join(p.expr if p.mode != ParMode.CONSTANT else str(p.val) for p in node.pars())
                           + ('\n' + node.text if isinstance(node, DAT) else '') for node in nodes)
        extra['capability_in_public_graph'] = bool(token and token in public)
        extra['pairing_environment_retained'] = 'SRP_T02_PAIRING' in os.environ
    elif kind == 'font':
        for node in op(SHELL).findChildren(type=textCOMP):
            for key, value in command['parameters'].items():
                getattr(node.par, key).val = value
    elif kind == 'metrics':
        ui.refresh()
        metrics = []
        for node in op(SHELL + '/Content').findChildren(type=textCOMP):
            ancestor = node
            visible = True
            while ancestor.path != SHELL:
                visible = visible and bool(ancestor.par.display.eval())
                ancestor = ancestor.parent()
            if visible:
                width, height = node.evalTextSize()
                metrics.append(dict(path=node.path, text=node.par.text.eval(),
                    box=[node.width, node.height], text_size=[width, height],
                    padding=[node.par.textpaddingl.eval()+node.par.textpaddingr.eval(),
                             node.par.textpaddingt.eval()+node.par.textpaddingb.eval()]))
        extra['text_metrics'] = metrics
    elif kind == 'open_window':
        for key, value in command['parameters'].items():
            getattr(op('/perform').par, key).val = value
        op('/perform').par.winopen.pulse()
    elif kind == 'capture':
        viewer = op(ROOT + '/Output/workbench_a_view')
        viewer.par.outputresolution = 'custom'
        viewer.par.resolutionw, viewer.par.resolutionh = int(op(SHELL).par.w.eval()), int(op(SHELL).par.h.eval())
        viewer.cook(force=True)
        pending_capture = (command, absTime.frame)
        return
    elif kind == 'finish_capture':
        viewer = op(ROOT + '/Output/workbench_a_view')
        ui.refresh()
        viewer.cook(force=True)
        viewer.save(str(probe_root / (command['id'] + '.png')))
        extra['capture_prime_frame'] = prime_frame
        extra['capture_frame'] = absTime.frame
        extra['viewer_cook_frame'] = viewer.cookAbsFrame
    elif kind == 'close_connection':
        bridge.close()
        bridge.view.disconnect('本机已解除配对')
    elif kind != 'state':
        raise ValueError('UNKNOWN_UI_PROBE_COMMAND')
    payload = dict(status(), **extra)
    payload['errors'] = list(op(SHELL).errors(recurse=True)) + list(op(SHELL).scriptErrors(recurse=True))
    payload['button_enabled'] = {name: bool(op(op(SHELL + '/Content/Header/Tools/' + name).fetch('operator_button_path')).par.enable.eval())
                                 for name in ('bookmark', 'circle_x')}
    (probe_root / (command['id'] + '.json')).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def onFrameStart(frame):
    global last_ui_ns, fixture_seq
    if not initialized:
        initialize()
    if not ready_written and absTime.frame > render_prime_frame:
        finish_render_prime()
    now = time.monotonic_ns()
    if now - last_ui_ns < 50_000_000:
        return
    last_ui_ns = now
    adapter = op(ROOT + '/Sources/UdpTelemetryAdapter/udp_callbacks').module._adapter()
    if fixture is not None:
        fixture_seq += 1
        packet = dict(fixture, frame_seq=fixture_seq)
        adapter.ingest_datagram(json.dumps(packet), now)
    bridge.poll()
    snapshot = adapter.read_snapshot(now)
    source = dict(snapshot.display_only['transport'])
    source.update(stream_state=snapshot.meta['stream_state'],
                  fallback_state=snapshot.telemetry.get('fallback_state'), fallback_reason=snapshot.telemetry.get('fallback_reason'))
    bridge.view.observe(snapshot.telemetry.get('session_id'), source)
    render()
    if probe_root:
        probe()


def onExit():
    bridge.close()


_native_frame = onFrameStart
def onFrameStart(frame):
    try:
        _native_frame(frame)
    except Exception:
        import traceback
        if probe_root:
            (probe_root / 'error.json').write_text(json.dumps({'error': traceback.format_exc()}), encoding='utf-8')
        for name in ('bookmark', 'circle_x'):
            wrapper = op(SHELL + '/Content/Header/Tools/' + name)
            op(wrapper.fetch('operator_button_path')).par.enable = False
        me.par.active = False
        raise
