import csv


class LivePanel:
    """Incrementally collect and render HPCC sender and receiver CSV traces."""

    WATCHES = ((1, 'hp-control.csv'), (2, 'hp-control.csv'),
               (3, 'hp-series.csv'))

    def __init__(self, target_flow, background_flow, queue_index):
        self.target_flow = target_flow
        self.background_flow = background_flow
        self.queue_index = queue_index
        self.rates = {}
        self.buffers = {}
        self.headers = {}
        self.senders = {}
        self.receivers = {}
        self.int_stats = {}
        self.errors = {}

    def poll(self, link, job):
        for host, name in self.WATCHES:
            key = (host, name)
            try:
                result = link.json(host, 'latest', job, attempts=1, timeout=.04)
                self.errors.pop(key, None)
                # Each response is self-contained. A missed poll cannot create a backlog.
                self.headers.pop(key, None)
                self.buffers.pop(key, None)
                self.ingest(host, name, result['data'])
                for flow_id, stats in (result.get('stats') or {}).items():
                    self.int_stats[int(flow_id)] = stats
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
                if records is self.receivers and previous:
                    dt = float(row['time_s']) - float(previous['time_s'])
                    if dt > 0:
                        delta = int(row['received_bytes']) - int(previous['received_bytes'])
                        self.rates[flow_id] = delta * 8e-6 / dt
                if previous is None or float(row['time_s']) >= float(previous['time_s']):
                    records[flow_id] = row
            except (ValueError, KeyError, csv.Error, StopIteration) as exc:
                self.errors[key] = 'invalid live CSV: ' + str(exc)[:80]

    @staticmethod
    def _mib(value):
        return float(value) / (1024 * 1024)

    def snapshot(self, elapsed, queue_sample, queue_time=None):
        return dict(time_s=elapsed, target=self.target_flow, queue_index=self.queue_index,
                    queue=queue_sample, queue_time_s=queue_time,
                    senders=dict(self.senders), receivers=dict(self.receivers),
                    int_stats=dict(self.int_stats),
                    goodput_mbps=dict(self.rates), errors=list(self.errors.values()))

    @staticmethod
    def _age(row, elapsed, key):
        t = float(row['time_s'])
        if int(row[key]) == 2**30:
            return '%.3f s  DONE' % t
        return '%.3f s%s' % (t, '  STALE' if elapsed-t > .35 else '')

    def _flow_lines(self, flow_id, label, elapsed):
        sender = self.senders.get(flow_id)
        receiver = self.receivers.get(flow_id)
        lines = ['%s flow %d' % (label, flow_id)]
        if sender:
            rate_label = 'last target' if int(sender['acked']) == 2**30 else 'target'
            lines.append('  H%d ACKed %.1f MiB | %s %.1f Mb/s | window %.1f KiB' % (
                flow_id, self._mib(sender['acked']), rate_label, float(sender['rate_Bps']) * 8e-6,
                float(sender['window_bytes']) / 1024))
            graded = self.int_stats.get(flow_id)
            if graded:
                span = lambda key: '%.0f/%.1f/%.0f' % (
                    graded[key]['min'], graded[key]['avg'], graded[key]['max']
                ) if key in graded else '–'
                lines.append('  ACK-echoed INT: q1=%s q2=%s cells '
                             '(250 ms min/avg/max) | util %.3f | retrans %s' % (
                                 span('q1_cells'), span('q2_cells'), float(sender['utilization']),
                                 sender['retransmissions']))
            else:
                lines.append('  ACK-echoed INT: q1=%s q2=%s cells | util %.3f | retrans %s' % (
                    sender['q1_cells'], sender['q2_cells'], float(sender['utilization']),
                    sender['retransmissions']))
            lines.append('  capacity %.3f / %.3f Gb/s | ACK sample %s' % (
                float(sender['cap1_Bps'])*8e-9, float(sender['cap2_Bps'])*8e-9,
                self._age(sender, elapsed, 'acked')))
        else:
            lines.append('  sender: waiting for HPCC ACK/control trace')
        if receiver:
            size = self._mib(receiver['received_bytes'])
            rate = '%.1f Mb/s' % self.rates[flow_id] if flow_id in self.rates else '...'
            lines.append('  H3 received: %.1f MiB | %s | sample %s' % (
                size, rate, self._age(receiver, elapsed, 'received_bytes')))
            n = min(32, int(size / 32))
            lines.append('  [%s%s]  %5.1f%% of 1 GiB' % ('#'*n, '.'*(32-n),size/10.24))
        else:
            lines.append('  H3 received: waiting for receiver trace')
        return lines

    def render(self, elapsed, queue_sample):
        lines = [
            'P4-101 | HPCC | %6.2f s | target %d | background %d' % (
                max(0, elapsed), self.target_flow, self.background_flow),
            'H1 + H2 -> Q196 -> Q134 -> H3    |    ACK + INT -> HPCC window',
        ]
        lines.extend(self._flow_lines(self.target_flow, 'TARGET', elapsed))
        lines.extend(self._flow_lines(self.background_flow, 'BACKGROUND', elapsed))
        if queue_sample:
            usage, watermark, drops, byte_count = queue_sample
            lines.append('BFRT egress queue #%d: usage=%s cells | watermark=%s\n'
                         '  cumulative drops=%s | TX register=%s bytes (32-bit)' % (
                             self.queue_index, usage, watermark, drops, byte_count))
        else:
            lines.append('BFRT egress queue #%d: waiting for sample' % self.queue_index)
        if self.errors:
            lines.append('Snapshot errors: ' + '; '.join(
                'H%d/%s: %s' % (host, name, error)
                for (host, name), error in sorted(self.errors.items())))
        return '\n'.join(lines)
