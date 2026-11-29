import unittest
from plc_server import PLCServer
from protocol import Message, FunctionCode, encode_message, decode_message


class TestReplay(unittest.TestCase):
    # These tests document WHY the replay attack works: the PLC has no freshness
    # check, so the same captured frame is accepted every time it arrives.

    def setUp(self):
        self.plc = PLCServer()

    def test_same_frame_accepted_twice(self):
        # Capture one legitimate WRITE as raw bytes, then feed those exact bytes
        # to the PLC twice. Both are accepted -- nothing distinguishes the replay
        # from the original, because the protocol carries no nonce/timestamp.
        captured = encode_message(
            Message(transaction_id=1, function_code=FunctionCode.WRITE, register=1, value=100)
        )

        first = self.plc.handle(decode_message(captured))
        self.assertEqual(first.value, 100)

        # operator returns the register to a safe state
        self.plc.handle(Message(transaction_id=2, function_code=FunctionCode.WRITE, register=1, value=0))
        self.assertEqual(self.plc.registers[1], 0)

        # replay the identical captured bytes -> accepted again, valve reopens
        second = self.plc.handle(decode_message(captured))
        self.assertEqual(second.value, 100)
        self.assertEqual(self.plc.registers[1], 100)

    def test_replayed_frame_is_byte_identical(self):
        # The attacker resends the recording verbatim; it need not be rebuilt.
        captured = encode_message(
            Message(transaction_id=42, function_code=FunctionCode.WRITE, register=1, value=100)
        )
        # round-tripping the raw bytes through decode/encode yields the same frame
        self.assertEqual(encode_message(decode_message(captured)), captured)


if __name__ == "__main__":
    unittest.main()
