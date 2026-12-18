"""Bikin icon.ico Scrcpy Launcher: kotak gelap membulat, outline HP,
segitiga play, titik hijau aksen. Dijalankan workflow sebelum PyInstaller,
jadi repo tidak perlu menyimpan file biner."""

from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# Kotak gelap membulat
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=52, fill=(23, 24, 28, 255),
                    outline=(44, 46, 53, 255), width=4)
# Outline HP
d.rounded_rectangle([78, 38, 178, 218], radius=22, outline=(232, 233, 236, 255), width=10)
# Segitiga play
d.polygon([(112, 96), (112, 160), (158, 128)], fill=(232, 233, 236, 255))
# Titik hijau aksen (status terhubung)
d.ellipse([188, 188, 226, 226], fill=(63, 185, 107, 255),
          outline=(23, 24, 28, 255), width=6)

img.save("icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                            (64, 64), (128, 128), (256, 256)])
print("icon.ico dibuat")
