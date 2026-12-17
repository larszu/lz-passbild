import unittest
import numpy as np
from lighting import background, lighting
from tether import devices, settings


class CameraTest(unittest.TestCase):
    def test_device_port(self):
        listing = "Model     Port\n------\nStudio DSLR     usb:001,005    \nSecond Camera   usb:002,003\n"
        self.assertEqual(devices(listing), [("Studio DSLR", "usb:001,005"), ("Second Camera", "usb:002,003")])

    def test_config(self):
        data = settings("/main/iso\nLabel: ISO\nType: RADIO\nChoice: 0 Auto\nChoice: 3 400\nEND\n/main/status\nReadonly: 1\nEND")
        self.assertEqual(data["/main/iso"]["options"][1], ("3", "400"))
        self.assertEqual(data["/main/status"]["Readonly"], "1")

    def test_light(self):
        for level in (58, 135, 211):
            face = np.full((200, 180), level, np.uint8)
            self.assertFalse(lighting(face)[1])
        face[:, :90] = 90
        self.assertIn("links", lighting(face)[0])
        face[:] = 255
        self.assertIn("Überstrahlung", lighting(face)[0])
        face[:] = 5
        self.assertIn("Schatten", lighting(face)[0])

    def test_side_shadow_and_texture(self):
        image = np.full((360, 280, 3), 195, np.uint8)
        self.assertFalse(background(image, None, None)[1])
        image[90:215, :45] = 90
        self.assertTrue(background(image, None, None)[1])
        image[:] = 195
        image[80:210:5, -40:] = 0
        self.assertTrue(background(image, None, None)[1])
