import unittest

from flow_panel import LivePanel


class LivePanelTests(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
