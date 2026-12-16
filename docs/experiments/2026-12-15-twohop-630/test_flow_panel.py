import unittest

from flow_panel import LivePanel


class LivePanelTests(unittest.TestCase):
    def test_snapshot_skips_missed_polls_and_computes_receiver_rate(self):
        class Fake:
            tick=1
            def json(self, host, op, job, **kw):
                assert op=='latest'
                if self.tick==2:
                    raise TimeoutError('missed')
                if host==3:
                    return dict(data='time_s,id,received_bytes\n'+
                        ''.join('%d,%d,%d\n'%(self.tick,i,self.tick*i*1000000) for i in (1,2)))
                return dict(data='time_s,id,acked\n%d,%d,42\n'%(self.tick,host))
        link=Fake()
        panel=LivePanel(2,1,196)
        panel.poll(link,'r131-1')
        link.tick=2
        panel.poll(link,'r131-1')
        self.assertEqual(len(panel.errors),3)
        self.assertEqual(panel.senders[1]['time_s'],'1')
        link.tick=10
        panel.poll(link,'r131-1')
        self.assertEqual(panel.senders[1]['time_s'],'10')
        self.assertFalse(panel.errors)
        self.assertEqual(panel.rates,{1:8.,2:16.})
        self.assertEqual(panel.snapshot(10.1,None)['target'],2)
        self.assertIn('STALE',panel._age(panel.senders[1],11,'acked'))
        self.assertIn('DONE',panel._age({'time_s':'5','acked':2**30},11,'acked'))

    def test_partial_csv_and_selected_background_flows(self):
        panel = LivePanel(1, 2, 196)
        control = ('time_s,id,acked,window_bytes,rate_Bps,utilization,q1_cells,'
                   'q2_cells,cap1_Bps,cap2_Bps,u1,u2,retransmissions\n')
        panel.ingest(1, 'hp-control.csv', control + '0.1,1,1048')
        panel.ingest(1, 'hp-control.csv',
                     '576,524288,1000000,0.5,12,8,2000000,3000000,0.2,0.3,1\n'
                     '0.1,2,2097152,262144,500000,0.25,4,6,1500000,2500000,0.1,0.2,0\n')
        series = ('time_s,id,received_bytes,acked_bytes,tx_packets,retransmissions,'
                  'rx_packets,duplicates\n0.2,1,786432,786432,10,1,12,0\n'
                  '0.2,2,1048576,1048576,10,0,12,0\n')
        panel.ingest(3, 'hp-series.csv', series)

        output = panel.render(1.0, [3, 9, 0, 4096])

        self.assertIn('target 1 | background 2', output)
        self.assertIn('ACKed 1.0 MiB', output)
        self.assertIn('H3 received: 0.8 MiB', output)
        self.assertIn('ACK-echoed INT: q1=12 q2=8 cells', output)
        self.assertIn('BACKGROUND flow 2', output)
        self.assertIn('BFRT egress queue #196: usage=3 cells', output)

    def test_poll_keeps_int_min_avg_max_for_the_window(self):
        control=('time_s,id,acked,window_bytes,rate_Bps,utilization,q1_cells,'
                 'q2_cells,cap1_Bps,cap2_Bps,u1,u2,retransmissions\n'
                 '1,1,42,1000,2000,0.5,3,2,250000000,500000000,0.5,0.25,0\n')
        graded={str(host):{'q1_cells':dict(min=1,avg=2.5,max=4,n=3),
                           'q2_cells':dict(min=0,avg=1.,max=2,n=3)} for host in (1,2)}
        class Fake:
            def json(self,host,op,job,**kw):
                assert op=='latest'
                if host==3:
                    return dict(data='time_s,id,received_bytes\n1,1,100\n')
                return dict(data=control,stats=graded)
        panel=LivePanel(1,2,196)
        panel.poll(Fake(),'job')
        self.assertEqual(panel.snapshot(1.1,[1,2,0,0])['int_stats'][1]['q1_cells']['max'],4)
        output=panel.render(1.1,[1,2,0,0])
        self.assertIn('q1=1/2.5/4',output)
        self.assertIn('q2=0/1.0/2',output)
        self.assertIn('250 ms min/avg/max',output)


if __name__ == '__main__':
    unittest.main()
