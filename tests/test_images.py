"""Picture questions: images.py's conversion, the builder's POST /lag/bilde and the pictures on /mediefiler."""

import io
import os
import struct
import zlib
from unittest import mock

from PIL import Image

import images
from audio import MediaError, save_upload
from tests.test_audio import AppTestCase, mp3


def photo(size=(4000, 3000), orientation=None, gps=True, fmt="JPEG", mode="RGB", color=(200, 60, 40)):
    """A camera-like picture: EXIF with the camera model, GPS position and orientation, plus XMP and a comment."""
    im = Image.new(mode, size, color)
    out = io.BytesIO()
    if fmt != "JPEG":
        im.save(out, fmt)
        return out.getvalue()
    exif = Image.Exif()
    exif[0x010F] = "PhoneCo"  # Make
    if orientation:
        exif[0x0112] = orientation
    if gps:
        exif[0x8825] = {1: "N", 2: (59.0, 54.0, 12.5)}  # the GPS block: GPSLatitudeRef, GPSLatitude
    im.save(out, "JPEG", exif=exif, xmp=b"<x:xmpmeta>secret place</x:xmpmeta>", comment=b"secret")
    return out.getvalue()


def noise(size=(400, 300)):
    """A JPEG that doesn't compress: random pixels (about 100 kB at the default size)."""
    out = io.BytesIO()
    Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3)).save(out, "JPEG", quality=95)
    return out.getvalue()


def png_header(width, height):
    """A PNG that claims to be width x height, with almost no pixel data: decoding it would need gigabytes."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * 100)) + chunk(b"IEND", b""))


class PrepareTest(AppTestCase):
    def prepare(self, data, name="x"):
        path = self.tmp / name
        path.write_bytes(data)
        return images.prepare(path), path

    def test_photo_is_turned_upright_scaled_and_stripped(self):
        source = photo(orientation=6)  # stored sideways, with "turn 90°" in the EXIF
        with Image.open(io.BytesIO(source)) as im:
            self.assertIn("xmp", im.info)
            self.assertTrue(im.getexif().get_ifd(0x8825))
        fmt, path = self.prepare(source)
        self.assertEqual(fmt.ext, ".jpg")
        self.assertEqual(fmt.label, "JPEG, 1440 × 1920")
        data = path.read_bytes()
        for secret in (b"PhoneCo", b"secret", b"Exif\0\0", b"xmpmeta"):
            self.assertNotIn(secret, data)
        with Image.open(path) as im:
            self.assertEqual(im.size, (1440, 1920))
            self.assertEqual(dict(im.getexif()), {})
            self.assertNotIn("xmp", im.info)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".")], [])

    def test_small_pictures_keep_their_size(self):
        fmt, _path = self.prepare(photo(size=(640, 480), gps=False))
        self.assertEqual(fmt.label, "JPEG, 640 × 480")

    def test_transparency_is_kept_as_png(self):
        fmt, path = self.prepare(photo(size=(300, 200), fmt="PNG", mode="RGBA", color=(0, 0, 0, 0)))
        self.assertEqual(fmt.ext, ".png")
        with Image.open(path) as im:
            self.assertEqual((im.format, im.mode), ("PNG", "RGBA"))
        # An alpha channel that is opaque everywhere is just a photo.
        fmt, _ = self.prepare(photo(size=(300, 200), fmt="PNG", mode="RGBA", color=(1, 2, 3, 255)))
        self.assertEqual(fmt.ext, ".jpg")

    def test_other_formats_become_jpeg(self):
        for fmt_name, mode in (("WEBP", "RGB"), ("GIF", "P"), ("JPEG", "CMYK"), ("PNG", "L")):
            im = Image.new(mode, (50, 40))
            out = io.BytesIO()
            im.save(out, fmt_name)
            fmt, path = self.prepare(out.getvalue())
            with Image.open(path) as stored:
                self.assertEqual((fmt.ext, stored.format, stored.mode), (".jpg", "JPEG", "RGB"), fmt_name)

    def test_animated_gif_keeps_its_first_frame(self):
        frames = [Image.new("RGB", (20, 20), color) for color in ((255, 0, 0), (0, 0, 255))]
        out = io.BytesIO()
        frames[0].save(out, "GIF", save_all=True, append_images=frames[1:])
        _, path = self.prepare(out.getvalue())
        with Image.open(path) as im:
            r, _g, b = im.getpixel((10, 10))
            self.assertGreater(r, 200)
            self.assertLess(b, 50)

    def test_other_files_are_refused(self):
        bmp = io.BytesIO()
        Image.new("RGB", (10, 10)).save(bmp, "BMP")  # Pillow reads it, but kviss doesn't take it
        for data in (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                     b"<html><script>alert(1)</script></html>", mp3(), bmp.getvalue(), photo()[:3000], b""):
            with self.assertRaises(images.ImageError, msg=data[:20]):
                self.prepare(data)

    def test_too_many_pixels_are_refused_before_decoding(self):
        with self.assertRaisesRegex(images.ImageError, r"for stort \(9000 × 9000 piksler\)"):
            self.prepare(png_header(9000, 9000))  # 81 megapixels
        with self.assertRaisesRegex(images.ImageError, "for stort"):
            self.prepare(png_header(100_000, 100_000))  # Pillow's own limit stops it when opening

    def test_save_upload_stores_the_converted_picture(self):
        media = self.tmp / "media"
        upload = photo(size=(800, 600))
        name, _fmt, reused = save_upload(io.BytesIO(upload), "Måke på taket.PNG", media,
                                        prepare=images.prepare, fallback="bilde")
        self.assertEqual((name, reused), ("make-pa-taket.jpg", False))
        self.assertNotIn(b"PhoneCo", (media / name).read_bytes())
        # The same upload again is the same converted file.
        self.assertEqual(save_upload(io.BytesIO(upload), "måke på taket.jpg", media, prepare=images.prepare)[::2],
                         ("make-pa-taket.jpg", True))
        name, _, _ = save_upload(io.BytesIO(photo(size=(80, 60))), "♪.jpg", media, prepare=images.prepare,
                                 fallback="bilde")
        self.assertEqual(name, "bilde.jpg")
        with self.assertRaises(MediaError):
            save_upload(io.BytesIO(b"<svg/>"), "x.svg", media, prepare=images.prepare)
        self.assertEqual(sorted(p.name for p in media.iterdir()), ["bilde.jpg", "make-pa-taket.jpg"])


def picture_quiz(title, image=None, answer_image=None, final=None):
    question = {"value": 100, "question": "Hvilken fugl?", "answer": "Måke"}
    if image:
        question["image"] = image
    if answer_image:
        question["answer_image"] = answer_image
    quiz = {"title": title, "categories": [{"name": "Fugler", "questions": [question]}]}
    if final:
        quiz["final"] = {"category": "Fugler", "question": "Og denne?", "answer": "Kråke", **final}
    return quiz


class ImageRouteTest(AppTestCase):
    def image(self, filename="måke.jpg", data=None, **kwargs):
        return self.post(photo(size=(800, 600)) if data is None else data, filename, url="/lag/bilde", **kwargs)

    def test_upload_converts_and_stores_the_picture(self):
        resp = self.image("Måke (IMG_1234).jpeg")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json(), {"file": "make-img-1234.jpg", "format": "JPEG, 800 × 600", "reused": False})
        self.assertNotIn(b"PhoneCo", (self.media / "make-img-1234.jpg").read_bytes())
        self.assertEqual(self.image("Måke (IMG_1234).jpeg").status_code, 200)  # the same picture: reused
        self.assertEqual(self.files(), ["make-img-1234.jpg"])

    def test_refused_uploads(self):
        for data, name in ((mp3(), "sang.jpg"), (b"<svg/>", "x.svg"), (b"", "tom.png")):
            resp = self.image(name, data)
            self.assertEqual(resp.status_code, 400, name)
            self.assertTrue(resp.get_json()["error"])
        self.assertEqual(self.client.post("/lag/bilde").get_json(), {"error": "Velg et bilde."})
        # And the audio route takes no pictures.
        self.assertEqual(self.post(photo(size=(80, 60)), "bilde.mp3").status_code, 400)
        self.assertFalse(self.media.exists() and self.files())

    def test_size_limit(self):
        with mock.patch("kviss.web.media.MAX_IMAGE_UPLOAD", 5000):
            small = photo(size=(40, 30), gps=False)
            self.assertLess(len(small), 5000)
            self.assertEqual(self.image("liten.jpg", small).status_code, 201)
            resp = self.image("stor.jpg", noise())
            self.assertEqual(resp.status_code, 413)
            self.assertIn("for stor", resp.get_json()["error"])

    def test_lists_and_previews_pictures_only(self):
        self.image("måke.jpg")
        self.post(mp3(), "sang.mp3")
        (self.media / "notes.txt").write_text("x")
        self.assertEqual([f["name"] for f in self.client.get("/api/media/bilde").get_json()], ["make.jpg"])
        self.assertEqual([f["name"] for f in self.client.get("/api/media/lyd").get_json()], ["sang.mp3"])
        resp = self.client.get("/lag/bilde/make.jpg")
        self.assertEqual((resp.status_code, resp.mimetype), (200, "image/jpeg"))
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
        resp.close()
        for name in ("sang.mp3", "notes.txt", "../kviss.db", "mangler.jpg"):
            self.assertEqual(self.client.get(f"/lag/bilde/{name}").status_code, 404, name)

    def test_quizzes_name_pictures_that_exist(self):
        self.image("måke.jpg")
        resp = self.client.post("/api/quizzes", json=picture_quiz("Fugler", "make.jpg", "make.jpg",
                                                                  final={"image": "make.jpg"}))
        self.assertEqual(resp.status_code, 201, resp.get_json())
        quiz = self.client.get("/api/quizzes/fugler").get_json()
        self.assertEqual(quiz["categories"][0]["questions"][0]["answer_image"], "make.jpg")
        self.assertEqual(quiz["final"]["image"], "make.jpg")
        self.assertEqual(self.client.get("/api/quizzes").get_json()[0]["pictures"], 1)
        resp = self.client.post("/api/quizzes", json=picture_quiz(
            "Feil", "mangler.jpg", "../make.jpg", final={"answer_image": "x.svg"}))
        self.assertEqual(resp.status_code, 400)
        problems = "\n".join(resp.get_json()["problems"])
        self.assertIn("'image': image file not found", problems)
        self.assertIn("'answer_image': must be inside", problems)
        self.assertIn("'final', 'answer_image': must be one of", problems)

    def test_needs_password_and_same_origin(self):
        client = self.make_client(password="s3cret")
        for url in ("/api/media/bilde", "/lag/bilde/make.jpg"):
            self.assertEqual(client.get(url).status_code, 401, url)
        self.assertEqual(self.image(client=client).status_code, 401)
        resp = self.image(client=client, headers={"Origin": "https://evil.example"})
        self.assertIn(resp.status_code, (401, 403))


class MediaPagePictureTest(AppTestCase):
    def setUp(self):
        super().setUp()
        for name in ("måke", "kråke", "ubrukt"):
            self.post(photo(size=(80, 60), color=(len(name) * 20, 0, 0)), f"{name}.jpg", url="/lag/bilde")
        self.post(mp3(), "sang.mp3")
        self.client.post("/api/quizzes", json=picture_quiz("Fugler", "make.jpg", final={"answer_image": "krake.jpg"}))

    def test_lists_pictures_with_what_uses_them(self):
        page = self.client.get("/mediefiler").get_data(as_text=True)
        self.assertIn('<img src="/lag/bilde/make.jpg"', page)
        self.assertIn('src="/lag/lyd/sang.mp3"', page)
        self.assertIn("4 filer", page)
        self.assertEqual(page.count('href="/lag/fugler">Fugler</a>'), 2)  # make.jpg, and krake.jpg in the final
        self.assertIn("Slett ubrukte filer (2,", page)  # ubrukt.jpg and sang.mp3

    def test_old_address_redirects(self):
        resp = self.client.get("/lydfiler")
        self.assertEqual((resp.status_code, resp.location), (301, "/mediefiler"))

    def test_files_used_by_the_final_are_kept_and_renamed_with_it(self):
        self.assertEqual(self.client.post("/mediefiler/slett", data={"name": "krake.jpg"}).status_code, 409)
        resp = self.client.post("/mediefiler/nytt-navn", data={"name": "krake.jpg", "new_name": "Kråke i snø"})
        self.assertIn("Oppdaterte Fugler", resp.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/quizzes/fugler").get_json()["final"]["answer_image"], "krake-i-sno.jpg")
        resp = self.client.post("/mediefiler/nytt-navn", data={"name": "make.jpg", "new_name": "Måke"})
        self.assertIn("allerede", resp.get_data(as_text=True))  # the same name: nothing to do
        self.assertEqual(self.client.post("/mediefiler/slett", data={"name": "ubrukt.jpg"}).status_code, 200)
        self.assertFalse((self.media / "ubrukt.jpg").exists())

    def test_upload_takes_audio_and_pictures(self):
        resp = self.post(photo(size=(80, 60), color=(1, 1, 1)), "Ny.jpg", url="/mediefiler/fil")
        self.assertEqual(resp.get_json()["file"], "ny.jpg")
        resp = self.post(mp3(frames=6), "Ny sang.mp3", url="/mediefiler/fil")
        self.assertEqual(resp.get_json()["file"], "ny-sang.mp3")
        resp = self.post(b"<svg/>", "x.svg", url="/mediefiler/fil")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("verken en lydfil eller et bilde", resp.get_json()["error"])
        resp = self.post(photo(size=(80, 60), color=(2, 2, 2)), "Uten js.png", url="/mediefiler", field="files")
        self.assertIn("uten-js.jpg", resp.get_data(as_text=True))
        with mock.patch("kviss.web.media.MAX_IMAGE_UPLOAD", 1000):
            resp = self.post(noise(), "stor.jpg", url="/mediefiler/fil")
            self.assertEqual(resp.status_code, 413)
