"""SatıCan: Zoho'daki müşteri adından hitap ("Ahmet Bey", "Ayşe Hanım").

Ad yalnız düzgünse kullanılır: ilk ad, cinsiyeti belli yaygın Türkçe adlardan biri olmalı. Küçük harf ya da
Türkçe karaktersiz yazım ("ayse", "omer") doğru yazımına çevrilir. Listede olmayan, sahte ya da hem kadın hem erkek
adı olabilen adlarda (Deniz, Umut, Ege gibi) hitap boş döner; ajan yalnız müşterinin söylediği adı kullanır.
"""

from __future__ import annotations

MALE = (
    "Abdulkadir Abdullah Abdurrahman Adem Adil Adnan Ahmed Ahmet Akın Ali Alican Alihan Alp Alparslan Alper Alperen "
    "Anıl Arda Arif Atakan Aydın Ayhan Aykut Aziz Bahadır Baran Barış Batuhan Bayram Bedirhan Bekir Berat Berk Berkant "
    "Berkay Berke Beytullah Bilal Birol Bora Buğra Burak Burhan Bülent Bünyamin Cafer Can Caner Celal Cemal Cem Cengiz "
    "Cenk Cihat Coşkun Cüneyt Çağatay Davut Devran Doğan Doğukan Dursun Ebubekir Efe Egemen Ekrem Emin Emir Emirhan "
    "Emrah Emre Emrullah Enes Engin Enis Ensar Enver Eray Ercan Erdal Erdem Erdoğan Eren Erhan Erkan Erol Ersin "
    "Ertuğrul Esat Eymen Eyüp Faruk Fatih Fehmi Ferdi Ferhat Fırat Fuat Furkan Gökay Gökhan Gürkan Halil Halit Hakan "
    "Hamit Hamza Harun Hasan Hüseyin İbrahim İdris İhsan İlker İlyas İsa İsmail İzzet Kaan Kadir Kağan Kamil Kemal "
    "Kenan Kerem Kerim Koray Kuzey Levent Mahir Mahmut Mehmet Melih Mert Mertcan Mesut Metehan Metin Mevlüt Mikail "
    "Miran Muhammed Muhammet Muharrem Murat Musa Mustafa Muzaffer Mücahit Mümin Müslüm Necati Nevzat Nihat Nurullah "
    "Oğuz Oğuzhan Okan Oktay Onur Orhan Osman Ozan Ömer Özcan Özkan Poyraz Ramazan Raşit Recep Resul Rıdvan Sabri "
    "Sadık Sait Salih Sami Samet Savaş Sedat Sefa Sefer Selahattin Selçuk Selim Selman Semih Serdar Sergen Serhat "
    "Serkan Servet Sezgin Sinan Soner Suat Süleyman Şaban Şahin Şenol Şükrü Taha Talha Taner Tarık Tayfun Tolga Tuğrul "
    "Tunahan Tuncay Turan Turgay Turgut Ufuk Ulaş Umutcan Uğur Utku Ünal Vedat Veli Veysel Volkan Yağız Yahya Yakup "
    "Yasin Yaşar Yavuz Yiğit Yılmaz Yunus Yusuf Yücel Zafer Ziya"
).split()
FEMALE = (
    "Aleyna Arzu Aslı Aslıhan Aylin Aynur Aysel Aysun Ayşe Ayşegül Ayşenur Ayten Azize Azra Bahar Banu Başak Begüm "
    "Berfin Berna Berra Betül Beyza Buket Burcu Buse Büşra Canan Cansu Cennet Ceren Ceyda Ceylan Çağla Çiğdem Damla "
    "Demet Didem Dilan Dilara Dilek Duygu Ebru Ebrar Ece Ecem Eda Elif Emel Emine Esin Esma Esra Ezgi Fadime Fatma "
    "Feyza Filiz Funda Gamze Gizem Gönül Gözde Gül Gülcan Gülçin Gülhan Gülşah Gülsüm Hacer Halime Handan Hande Hatice "
    "Havva Hazal Hilal Hülya İlayda İlknur İpek İrem Işıl Kadriye Kardelen Kevser Kübra Lale Leyla Melda Melek Melike "
    "Melis Melisa Meltem Meral Merve Meryem Mine Miray Müge Naz Nazlı Nehir Neslihan Nesrin Nihal Nihan Nilay Nilgün "
    "Nisa Nur Nuray Nurcan Nurdan Nursel Öykü Özge Özlem Öznur Pelin Pınar Rabia Rana Rukiye Rümeysa Seda Sedef "
    "Seher Selda Selen Selin Selma Sema Semanur Semra Sena Serap Serpil Sevda Sevgi Sevim Sevinç Sıla Sibel Simge Sinem "
    "Songül Sude Sultan Suna Sümeyye Şebnem Şenay Şeyda Şeyma Şirin Şule Tuana Tuba Tuğba Tuğçe Tülay Türkan Vildan "
    "Yağmur Yaren Yasemin Yeliz Yeşim Zehra Zeliha Zeynep Zuhal"
).split()

_FOLD = str.maketrans("çğıöşü", "cgiosu")


def _fold(name: str) -> str:
    """'İbrahim', 'i̇brahim', 'ibrahim' → 'ibrahim' (Türkçe büyük/küçük harf ve karaktersiz yazım aynı anahtar)."""
    lower = name.replace("İ", "i").replace("I", "ı").lower().replace("̇", "")
    return lower.translate(_FOLD)


_KNOWN = {_fold(n): (n, "Bey") for n in MALE} | {_fold(n): (n, "Hanım") for n in FEMALE}


def address(full_name: str | None) -> str:
    """Saf: Zoho adından hitap ('ahmet yılmaz' → 'Ahmet Bey'); ad düzgün değilse boş."""
    words = (full_name or "").split()
    if not words or any(ch.isdigit() or ch == "@" for ch in full_name or ""):
        return ""
    known = _KNOWN.get(_fold(words[0]))
    return f"{known[0]} {known[1]}" if known else ""
