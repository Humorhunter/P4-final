import csv


class LivePanel:
    """Incrementally collect and render HPCC sender and receiver CSV traces."""

    WATCHES = ((1, 'hp-control.csv'), (2, 'hp-control.csv'),
               (3, 'hp-series.csv'))

    def __init__(self, target_flow, background_flow, queue_index):
        self.target_flow = target_flow
        self.background_flow = background_flow
        self.queue_index = queue_index
        self.offsets = {}
        self.buffers = {}
        self.headers = {}
        self.senders = {}
        self.receivers = {}
        self.errors = {}

    def poll(self, link, job):
        for host, name in self.WATCHES:
            key = (host, name)
            offset = self.offsets.get(key, 0)
            try:
                result = link.json(host, 'tail', job, name, offset, 500,
                                   attempts=1, timeout=.06)
                self.offsets[key] = int(result['offset'])
                self.errors.pop(key, None)
                self.ingest(host, name, result['data'])
            except Exception as exc:
                self.errors[key] = str(exc).replace('\n', ' ')[:100]

    def ingest(self, host, name, data):
        key = (host, name)
        lines = (self.buffers.get(key, '') + data).splitlines(keepends=True)
        self.buffers[key] = ''
        if lines and not lines[-1].endswith(('\n', '\r')):
            self.buffers[key] = lines.pop()
        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            try:
                if key not in self.headers:
                    self.headers[key] = next(csv.reader([line]))
                    continue
                values = next(csv.reader([line]))
                if len(values) != len(self.headers[key]):
                    raise ValueError('CSV column count mismatch')
                row = dict(zip(self.headers[key], values))
                flow_id = int(row['id'])
                records = self.receivers if name == 'hp-series.csv' else self.senders
                previous = records.get(flow_id)
                if previous is None or float(row['time_s']) >= float(previous['time_s']):
                    records[flow_id] = row
            except (ValueError, KeyError, csv.Error, StopIteration) as exc:
                self.errors[key] = 'invalid live CSV: ' + str(exc)[:80]

    @staticmethod
    def _mib(value):
        return float(value) / (1024 * 1024)

    def _flow_lines(self, flow_id, label):
        sender = self.senders.get(flow_id)
        receiver = self.receivers.get(flow_id)
        lines = ['%s flow %d' % (label, flow_id)]
        if sender:
            lines.append('  sender: ACKed %.1f MiB | rate %.2f MB/s | window %.1f KiB | '
                         'util %.3f | retrans %s' % (
                             self._mib(sender['acked']), float(sender['rate_Bps']) / 1e6,
                             float(sender['window_bytes']) / 1024,
                             float(sender['utilization']), sender['retransmissions']))
            lines.append('  ACK-echoed INT: q1=%s q2=%s cells | cap1=%s cap2=%s B/s' % (
                sender['q1_cells'], sender['q2_cells'], sender['cap1_Bps'],
                sender['cap2_Bps']))
        else:
            lines.append('  sender: waiting for HPCC ACK/control trace')
        if receiver:
            lines.append('  H3 received: %.1f MiB' % self._mib(receiver['received_bytes']))
        else:
            lines.append('  H3 received: waiting for receiver trace')
        return lines

    def render(self, elapsed, queue_sample):
        lines = [
            'HPCC live flow demo | %.1f s | target %d | background %d' % (
                max(0, elapsed), self.target_flow, self.background_flow),
            'Feedback: DATA -> switch adds INT -> ACK+INT returns -> HPCC updates rate/window.',
        ]
        lines.extend(self._flow_lines(self.target_flow, 'TARGET'))
        lines.extend(self._flow_lines(self.background_flow, 'BACKGROUND'))
        if queue_sample:
            usage, watermark, drops, byte_count = queue_sample
            lines.append('BFRT egress queue #%d: usage=%s cells | watermark=%s | '
                         'drops=%s | bytes=%s' % (
                             self.queue_index, usage, watermark, drops, byte_count))
        else:
            lines.append('BFRT egress queue #%d: waiting for sample' % self.queue_index)
        if self.errors:
            lines.append('Tail errors: ' + '; '.join(
                'H%d/%s: %s' % (host, name, error)
                for (host, name), error in sorted(self.errors.items())))
        return '\n'.join(lines)
