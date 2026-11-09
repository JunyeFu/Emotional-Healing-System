"""Local operator view state; it cannot change telemetry, quality or session control."""
class OperatorView:
    def __init__(self):
        self.pair_info = None
        self.pending = None
        self.history = []
        self.alarms = []
        self.abort_confirmation = False
        self._abort_confirmed = False
        self.terminal = False
        self.error = None
        self._invalid_frames = 0

    @property
    def can_request(self):
        return bool(self.pair_info and self.pair_info['authorized'] and self.pair_info['allowed_actions']
                    and not self.pending and not self.terminal and self.error is None)

    def pair(self, info):
        self.pair_info = dict(info)
        self.error = None
        self.terminal = info['core_status'] in ('COMPLETED', 'ABORTED')
        self.abort_confirmation = self._abort_confirmed = False

    def disconnect(self, reason):
        self.pair_info = None
        self.error = reason
        self.abort_confirmation = self._abort_confirmed = False

    def ask_abort(self):
        self.abort_confirmation = self.can_request

    def cancel_abort(self):
        self.abort_confirmation = self._abort_confirmed = False

    def confirm_abort(self):
        if self.abort_confirmation and self.can_request:
            self.abort_confirmation = False
            self._abort_confirmed = True
            return 'abort'
        return None

    def begin_request(self, action, request_id):
        if not self.can_request or action not in self.pair_info['allowed_actions']:
            raise ValueError('OPERATOR_UI_NOT_AUTHORIZED')
        if action == 'abort' and not self._abort_confirmed:
            raise ValueError('OPERATOR_UI_ABORT_CONFIRMATION_REQUIRED')
        self._abort_confirmed = False
        self.pending = dict(kind='request', request_id=request_id, action=action,
                            session_id=self.pair_info['session_id'], status='waiting', text='等待Python结果')
        self.history.append(self.pending)

    def finish_request(self, result):
        if self.pending is None or any(result[k] != self.pending[k] for k in ('request_id', 'session_id', 'action')):
            raise ValueError('OPERATOR_UI_RESULT_MISMATCH')
        if result['status'] == 'applied' and result['durably_recorded']:
            if result['action'] == 'manual_mark':
                text = '人工标记已记录'
            else:
                self.terminal = True
                text = 'Python已中止 · ' + ('Unity已应用控制' if result['control_delivery'] == 'unity_applied' else 'Unity控制交付失败')
        elif result['status'] == 'rejected':
            text = '请求被拒绝：' + str(result['reason_code'])
            if result['reason_code'] == 'TD_OPERATOR_NOT_AUTHORIZED':
                self.disconnect('操作权限已撤回')
        else:
            text = '请求失败，未取得保存回执：' + str(result['reason_code'])
            self.disconnect('请求失败，需重新核对连接')
        self.pending.update(result, text=text)
        self.pending = None

    def fail_pending(self, reason):
        if self.pending is not None:
            self.pending.update(status='failed', text='请求结果未知：' + reason, durably_recorded=False)
            self.pending = None
        self.disconnect(reason)

    def _alarm(self, code, active, detail):
        current = next((a for a in reversed(self.alarms) if a['code'] == code and a['active']), None)
        if active and current is None:
            current = dict(id='ALARM-' + str(len(self.alarms) + 1), code=code, active=True,
                           detail=detail, acknowledged=False)
            self.alarms.append(current)
            self.history.append(dict(kind='alarm', text=detail, alarm_id=current['id']))
        elif not active and current is not None:
            current['active'] = False
            self.history.append(dict(kind='alarm', text='来源已恢复：' + code, alarm_id=current['id']))
        elif current is not None:
            current['detail'] = detail

    def observe(self, session_id, source):
        if self.pair_info and session_id and session_id != self.pair_info['session_id']:
            self.disconnect('会话不符，操作已禁用')
        self._alarm('TELEMETRY_DISCONNECTED', source.get('stream_state') == 'DISCONNECTED', '遥测断流：显示末帧历史值')
        invalid = source.get('invalid_frames', 0)
        self._alarm('INVALID_TELEMETRY', bool(source.get('last_error')) or invalid > self._invalid_frames,
                    '遥测异常：' + str(source.get('last_error') or 'INVALID_FRAME_COUNT_INCREASED'))
        if not source.get('last_error'):
            self._alarm('INVALID_TELEMETRY', False, '')
        self._invalid_frames = invalid
        self._alarm('FALLBACK', source.get('fallback_state') in ('DEGRADED', 'UNUSABLE'),
                    '当前降级：' + str(source.get('fallback_reason') or source.get('fallback_state')))

    def acknowledge_alarm(self, alarm_id):
        alarm = next(a for a in self.alarms if a['id'] == alarm_id)
        if not alarm['acknowledged']:
            alarm['acknowledged'] = True
            self.history.append(dict(kind='alarm', text='本机确认告警：' + alarm['detail'], alarm_id=alarm_id))

    def visible_history(self, kind='all'):
        return [dict(row) for row in self.history if kind == 'all' or row['kind'] == kind]
