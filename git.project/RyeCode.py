import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import requests#(ileride API çağrıları yapmak için kullanılacak)
import time 

# Pandas ayarlarini degistir: tum satir ve sutunlari goster
pd.set_option('display.max_rows', None)#pn.setoptipn()=>pandasın görüntüleme ayarlarını değiştirir.
pd.set_option('display.max_columns', None)
#tüm satırları ve sütunları sınır olmadan gösterir
#sınırdan kasıt=


# 1. VERIYI OKUMA VE ON ISLEME (Data Loading and Preprocessing)
# -----------------------------------------------------------

file_path = "test_clean_first5.xlsx" #okunacak dosyanın yolu ve adı
SLEEP_DURATION = 0 #simülasyonun çalışma hızını kontrol etmek için

# Sabit sutun isimleri tanimlama (Kolaylik +kodda tekrar yazmaktan kurtarı+yazım hatalarını önler time yerine Time yazsak sıkıntı)

COL_TIME = 'time' 
COL_PV = 'pv_production'
COL_WIND = 'wind_production'
COL_CONSUMPTION = 'consumption'
COL_SPOT_PRICE = 'spot_market_price'

try:#dosya bulunmazsa veya sütunlar eksikse program çökmek yerine kontrollü hata verir

    # Excel dosyasini okuma ve sadece gerekli sutunlari kopyalama
    df = pd.read_excel(file_path) #excel dosyasını pandas dataframe ine dönüştürür
    df_data = df[[COL_TIME, COL_PV, COL_WIND, COL_CONSUMPTION, COL_SPOT_PRICE]].copy()
    #sadece belirttiğim sütunları seçer (diğerlerini atar)    
    #sonuna eklediğimiz .copy() kopyasını oluşturur ve böylelikle orijinal dataframe etkilenir




    # Zaman sutununu datetime formatina cevirip, 'Day' sutununu olusturma
    try:
        df_data[COL_TIME] = pd.to_datetime(df_data[COL_TIME])
        #zaman verisini pythondaki pandasın anlayacağı formata çevirir
        df_data['Day'] = df_data[COL_TIME].dt.date#tarih kısmını alır saat kısmını atar
    except Exception:#zaman donusumu basarısız olursa,veri bozuksa veya başka formattaysa

        # Eger zaman verisi tam degilse, satir indeksine gore gunu hesapla (her 24 saat = 1 gun)
        df_data['Day'] = np.floor(df_data.index / 24).astype(int) 
        #alternatif tarih olusturma=df_data.index df deki satı numaraları
        #/24 her 24 satırı 1 gün kabul eder
        #np.floor()asagı yuvarlama
        #astype(int) tam sayıya cevirir

except (FileNotFoundError, KeyError) as e:
    print(f"HATA: Dosya veya sutun hatasi: {e}")
    exit()


# 2. SABIT PARAMETRELER VE BASLANGIC DEGERLERI (Constants and Initial State)
# -----------------------------------------------------------

# Sistem parametreleri (Batarya ve Hidrojen Depolama Boyutlari)
DEFAULT_BATTERY_CAPACITY_KWH = 1000 
DEFAULT_BATTERY_RATE_KW = 200      # Maksimum sarj/desarj hizi
DEFAULT_HYDROGEN_CAPACITY_KWH = 5000
DEFAULT_HYDROGEN_RATE_KW = 100     # Maksimum sarj/desarj hizi

# Tarife parametreleri (Maliyetleri hesaplamak icin)
DEFAULT_ENERGY_TARIFF = 0.05       # Enerji ithalati uzerine eklenen tarife
DEFAULT_PEAK_TARIFF = 10           # En yuksek cekilen guc icin uygulanan ceza/ucret

energy_tariff = DEFAULT_ENERGY_TARIFF
peak_tariff = DEFAULT_PEAK_TARIFF

# Enerji depolama sistem durumlari (Global degiskenler, bu sistemlerin anlik durumunu tutar)
battery_state = {
    'capacity': 0, 'max_charge_rate': 0, 'efficiency': 0.85, 'current_energy': 0
}
hydrogen_state = {
    'capacity': 0, 'max_charge_rate': 0, 'efficiency': 0.325, 'current_energy': 0
}

# Grid durumu (Sebeke baglantisi ve maliyet takibi icin)
grid_state = {
    'import_energy': [], # Her saat grid'den ne kadar cekildi
    'peak_power': 0,     # En yuksek anlik cekilen guc
}

# simülasyon ilerledikçce her saat yeni değerler eklenecek.o yüzden liste oluşturuyouz
battery_soc_history = []
hydrogen_soc_history = []
import_history = []
time_history = []





#sistem fonksiyonları



# Batarya sistemini baslatma fonksiyonu (Degerleri atar)
def init_battery(capacity_kwh, max_charge_rate_kw, efficiency=0.85):
    battery_state.update({'capacity': capacity_kwh, 'max_charge_rate': max_charge_rate_kw, 'current_energy': 0, 'efficiency': efficiency})
#.update() = sözlüğün içeriğini günceller


# Hidrojen sistemini baslatma fonksiyonu  (Degerleri atar)

def init_hydrogen(capacity_kwh, max_charge_rate_kw, efficiency=0.325):
    hydrogen_state.update({'capacity': capacity_kwh, 'max_charge_rate': max_charge_rate_kw, 'current_energy': 0, 'efficiency': efficiency})



# Batarya sarj fonksiyonu (Net enerji kazanimini hesaplar ve durumu gunceller)
def charge_battery(power_kw, duration_hours):
    # Pilin alabilecegi net enerji miktari: hizi, kalan kapasiteyi ve verimliligi dikkate alir
    energy_to_add_net = min(power_kw * duration_hours * battery_state['efficiency'], 
                        battery_state['capacity'] - battery_state['current_energy'], 
                        battery_state['max_charge_rate'] * duration_hours * battery_state['efficiency'])
    #.min() fonksiyonu ile şu 3 sınırdan en küçüğünü alır
    #1) istenen enerji * verimlilik
    #2) kalan boş kapasite
    #3) maximum şarj hızı limiti

    battery_state['current_energy'] += energy_to_add_net
    return energy_to_add_net # Sisteme net giren enerji (kayiptan sonraki depolanan enerji)

# Batarya desarj fonksiyonu (Pilden ne kadar enerji cekildigini hesaplar ve durumu gunceller)

def discharge_battery(power_kw, duration_hours):
    # Cekilebilecek maksimum enerji miktari: istegi, mevcut enerjiyi ve desarj hizini dikkate alir
    energy_to_remove = min(power_kw * duration_hours, battery_state['current_energy'], battery_state['max_charge_rate'] * duration_hours)
    battery_state['current_energy'] -= energy_to_remove
    battery_state['current_energy'] = max(battery_state['current_energy'], 0)
    return energy_to_remove
#yine 3 sınır
#1) istenen enerji
#2) mevcut depolanan enerji
#3) max discharge hızı

# Hidrojen sarj fonksiyonu (Net enerji kazanimini hesaplar ve durumu gunceller)
def charge_hydrogen(power_kw, duration_hours):
    # Hidrojenin alabilecegi net enerji miktari: hizi, kalan kapasiteyi ve verimliligi dikkate alir
    energy_to_add_net = min(power_kw * duration_hours * hydrogen_state['efficiency'], 
                        hydrogen_state['capacity'] - hydrogen_state['current_energy'], 
                        hydrogen_state['max_charge_rate'] * duration_hours * hydrogen_state['efficiency'])
                        
    hydrogen_state['current_energy'] += energy_to_add_net
    return energy_to_add_net # Sisteme net giren enerji (kayiptan sonraki depolanan enerji)

# Hidrojen desarj fonksiyonu (Depodan ne kadar enerji cekildigini hesaplar ve durumu gunceller)
def discharge_hydrogen(power_kw, duration_hours):
    # Cekilebilecek maksimum enerji miktari: istegi, mevcut enerjiyi ve desarj hizini dikkate alir
    energy_to_remove = min(power_kw * duration_hours, hydrogen_state['current_energy'], hydrogen_state['max_charge_rate'] * duration_hours)
    hydrogen_state['current_energy'] -= energy_to_remove
    hydrogen_state['current_energy'] = max(hydrogen_state['current_energy'], 0)
    return energy_to_remove

# Enerji dengeleme fonksiyonu - Uretim, Tuketim, Depolama ve Sebeke arasindaki akisi yonetir
def energy_balance(wind_power, pv_power, consumption):
    total_renewable = wind_power + pv_power
    net_production = total_renewable - consumption # Pozitif ise Fazla, Negatif ise Acik var
    energy_deficit = -net_production # Pozitif deger Acigi gosterir
    #total renewable =toplam yenilenebilir
    #netproduction=üretim - tüketim
    #+ çıkarsa fazla üretim vardır ,depolamaya veya şebekeye
    #- çıkarsa depodan veya şebekeden enerji çekilecek

    #enegy_deficit yani açık miktarı (pozitif olmalıdır)

    # Detay takibi icin baslangic degerleri
    #tüm değişkenler sıfırdan başlatıldı

    grid_import = 0
    charged_battery_input = 0    # Bataryaya giden ham enerji (kayip dahil, sebekeden/RE'den cekilen miktar)
    charged_hydrogen_input = 0   # Hidrojene giden ham enerji (kayip dahil, sebekeden/RE'den cekilen miktar)
    discharged_battery = 0       # Bataryadan cikan enerji (net)
    discharged_hydrogen = 0      # Hidrojenden cikan enerji (net)

    if energy_deficit > 0:
        #öncelik sırası:
        #1) önce batarya(hızlı,verimli) 
        #2) sonra hidrojen (büyük kapasite)
        #3) en son şebeke (pahalı)
        # DURUM 1: Enerji Acigi Var (Tuketim > Uretim) -> Once Desarj, Sonra Ithalat
        
        # 1. Bataryadan Desarj et
        discharged_battery = discharge_battery(min(energy_deficit, battery_state['max_charge_rate']), 1)
        #iki değerden küçük olanı al ,1 1 saatlik süreyle(simülasyon saatlik olacak)
        #,1 kısmının detaylı açıklaması=
        energy_deficit -= discharged_battery
        #açığı giderilen miktar kadar azalt=
        #detaylı açıkla burayı
        
        # 2. Hidrojenden Desarj et (Eger hala acik varsa)(batarya yetmediyse)
        if energy_deficit > 0:
            discharged_hydrogen = discharge_hydrogen(min(energy_deficit, hydrogen_state['max_charge_rate']), 1)
            energy_deficit -= discharged_hydrogen
            #aynı mantık
            
        # 3. Grid'den Ithal et (Eger hala acik varsa)
        if energy_deficit > 0:
            grid_import = energy_deficit
            grid_state['peak_power'] = max(grid_state['peak_power'], grid_import) # Peak'i takip et
            #kalan açığın tamamını şebekeden alır
            #ardından şebeke kullanıldığı için geçmile şimdi çekileni kıyasalr ve max hangisiyse onu grid importa atar




    else:#enerji açığı yoksa
        #öncelik sırası
        #1) batarya
        #2) hidrojen
        #3) boşa(hepsi doldu enerji depolayacak yer yok)

        # DURUM 2: Enerji Fazlasi Var (Uretim > Tuketim) -> Depolama sistemlerini Sarj et
        energy_surplus = -energy_deficit
        
        # 1. Bataryayi Sarj Et (Once Pili doldur)
        #hızlı şarj,verimli . bu yüzden öncelik bataryaya verilir
        power_for_battery = min(energy_surplus, battery_state['max_charge_rate'])
        #(fazlalık ve batarya hızı arasından) minimum olanı seçer

        net_energy_gained = charge_battery(power_for_battery, 1) 
        #depoya giren net enerji (verim kaybından sonra)
        #,1 şu demek=
        

        net_energy_gained = charge_battery(power_for_battery, 1)
        #power_for_battery=pilin şarj etmek istediğimiz güç miktarı
        #1 saatlik şarj süresi
        #charge_battery() fonksiyonu pilin verim kaybından sonra depoladığı net enerjiyi döndürür

        charged_battery_input = net_energy_gained / battery_state['efficiency']
        #ham enerji miktarnını verir çünkü verimliliğe bölündü

        energy_surplus -= charged_battery_input
        #energy_surplus:başlangıçtaki enerji fazlası
        #charged_battery_input pil şarju için kullanılan ham enerji
        #fazlalıktan pil şarkı için kullanılan enerjiyi çıkarır
        
        
        #önemli:kayıplar da fazlalıktan karşılanır
        



        ###########################
        ###########################
        ###########################
        ###########################
        ###########################

        #aynı mantık, batarya yetmeze hidrojen
        # 2. Hidrojeni Sarj Et (Eger hala fazlalik varsa)
        #sonra hidrojen (büyük kapasite)
        if energy_surplus > 0:
            power_for_hydrogen = min(energy_surplus, hydrogen_state['max_charge_rate'])
            net_energy_gained_h2 = charge_hydrogen(power_for_hydrogen, 1)
            if hydrogen_state['efficiency'] > 0 and net_energy_gained_h2 > 0:
                charged_hydrogen_input = net_energy_gained_h2 / hydrogen_state['efficiency'] # Kayip dahil giris
            energy_surplus -= charged_hydrogen_input
            
        # Kalan fazlalik (energy_surplus), sisteme geri verilmez veya satilmaz (bu simulasyonda)
        #kalan fazlalık boşa gider

        grid_import = 0 

    grid_state['import_energy'].append(grid_import) # Global ithalati kaydet
    #şebeke ithalarını tarihsel veriye ekle
    
    # Detayli ciktilari sozluk olarak dondur (Pandas DataFrame'e kaydetmek icin)
    #sözlük oluşturmak pandasta etkili yöntemdir
    #her değişken ayrı bir sütun olur
    #
    return {
        'grid_import_kwh': grid_import,
        'charged_battery_input': charged_battery_input, 
        'discharged_battery': discharged_battery,       
        'charged_hydrogen_input': charged_hydrogen_input, 
        'discharged_hydrogen': discharged_hydrogen       
    }

# Saatlik maliyet hesaplama fonksiyonu
#formül=(spot fiyat +tarife)*ithalat miktarı
#spot fiyat :piyasa anlık elektrik fiyatı
#enerji tarifesi sabit ek ücret

def calculate_hourly_cost(spot_price, energy_tariff, grid_import_kwh):
    return (spot_price + energy_tariff) * grid_import_kwh


# Toplam kumulatif enerji maliyeti hesaplama fonksiyonu
####### Buradaki fonksiyon özümsenecek bilmediğimiz logic var
#list comprehension 
#detaylı incele ve detaylı açıklama yaz


def calculate_total_cumulative_energy_cost(spot_prices, energy_tariff):
    """Tum simulasyon boyunca biriken enerji ithalat maliyetini hesaplar."""
    current_length = len(grid_state['import_energy'])
    energy_cost = sum([
        (spot_prices[i] + energy_tariff) * grid_state['import_energy'][i]
        for i in range(current_length)
    ])
    return energy_cost






# Nihai toplam maliyet hesaplama fonksiyonu (Enerji + Peak)
def calculate_final_total_cost(spot_prices, energy_tariff, peak_tariff):
    """Nihai Enerji Maliyeti + Nihai Peak Maliyeti."""
    cumulative_energy_cost = calculate_total_cumulative_energy_cost(spot_prices, energy_tariff)
    peak_cost = peak_tariff * grid_state['peak_power']#zirve cezası
    return cumulative_energy_cost + peak_cost
    #maliyetin 2 bileşeni var
    #1> enerji maliyeti
    #2> en yüksek anlık güç için ceza
    #toplam maliyet=enerji +zirve







# Batarya doluluk orani hesaplama fonksiyonu (State of Charge - SOC)
def get_battery_state_of_charge():#%olarak doluluk
    #formül=(mevcut enerji/kapasite)*100
    return (battery_state['current_energy'] / battery_state['capacity']) * 100 if battery_state['capacity'] > 0 else 0
#burada if else in değişik kullanımı var onu öğren 1
#sıfıra bölme hatasını önlemek için + kapasite sıfır veya negatifse(başlatılmamışsa) %0 a döndermek için yapıldı yapıldı



#aynı mantık
# Hidrojen doluluk orani hesaplama fonksiyonu (State of Charge - SOC)
def get_hydrogen_state_of_charge():
    return (hydrogen_state['current_energy'] / hydrogen_state['capacity']) * 100 if hydrogen_state['capacity'] > 0 else 0


# 4. SIMULASYON VE VERI KAYIT (Main Simulation Loop)
# -----------------------------------------------------------

if not df_data.empty:#veri çerçevesinde (yani df_data) veri olup olmadığını kontrol ediyoruz
    #boş bir df ile simülasyon çalıştırmayı önlemek için güvenlik kontrolü

    
    
    # Depolama sistemlerini baslangic degerleriyle baslat
    init_battery(DEFAULT_BATTERY_CAPACITY_KWH, DEFAULT_BATTERY_RATE_KW)#pil depolama sistemini başlangıç durumuna getirmek için var

    init_hydrogen(DEFAULT_HYDROGEN_CAPACITY_KWH, DEFAULT_HYDROGEN_RATE_KW)
    
    # Spot fiyatlarini listeye cevir (Maliyet hesaplamasi icin)
    hourly_spot_prices = df_data[COL_SPOT_PRICE].tolist()#df_data[] belirtilen sütunu seçer
    #pandas serie ini python listesine dönüştürür

    # DETAYLI TAKIP LISTESI: Her saatlik sonucu buraya kaydedecegiz
    detailed_history_list = [] 
    
    # Raporlama basligi ve ayirici cizgiyi hazirla
    #

    #pythonda esetik görünmesi için f"string " formatıyla ve 'text':<n ifadesiyle kolon genişliğini belirleyerek çıktı oluşturur

    header = (
        f"| {'Saat':<4} | {'Zaman':<19} | {'ONCEKI Pil SOC':<15} | {'SON Pil SOC':<11} | "
        f"{'ONCEKI Hidrojen SOC':<18} | {'SON Hidrojen SOC':<14} | "
        f"{'SAATLIK MALIYET':<17} | {'GUNLUK KUM. MALIYET':<21} |"
    )
    separator = "=" * (len(header) + 4) #başlık altına ayırıcı çizgi oluşturmak için var
    #len (header) başlığın karakter uzunluu
    #+4 kenarlık boşlukları ekleme


    print(f"\n--- SIMULASYON BASLATILIYOR ({len(df_data)} Saat) ---")
    #len(df_data) satır sayısına tekabül eder

    
    # Gun takibi icin degiskenler
    current_day = None#mevcut günü takip etmek,ilk değer ataması yapmak
    #pythonda None =boş/nötr

    day_counter = 0#kaçıncı günde olduğumzuus aymak için var,gün numaralarını artırmak için kullanacağız

    daily_cumulative_cost = 0 # Gunluk maliyet sifirlayici
    #her saat için maliyetleri toplayacak=toplam maliyeti hesaplayacak


    # Ana simulasyon dongusu - Her satir bir saati temsil eder
    for index, row in df_data.iterrows():
        #BURANIN DETAYLI AÇIKLAMASI YAPILACAK,TAM OGREN
        
        # Yeni gun kontrolu#her yerni güne özel işlemler yapmak için

        if row['Day'] != current_day:#günün değişip değişmediğni buradan kontrol ediyoruz
            #row['Day']=>Mevcut satırın gün bilgisi
            #current day önceki gün olmuş oluyo none dan başlattık
            #eşit değilse yeni gün başlamış demektir
            #BURASI GÜZEL TEKRAR BAKILACAK***

            if index > 0:#ilk satırda (index=0) önceki gün yoktur
                #ilk gün hariç diğer günlerde ,önceki günün sonuçlarını yazdırmak
                print(separator)#gün sonu bilgilerini ayrımak,görsellik katar



                # Onceki gunun toplam maliyetini yazdir
                #gün sonu özet yazdırmak için var
                #{daily_cumulative_cost:.4f} 4 ondalık basamaklı maliyet
                #.ljust(110) 110 karakter genişliğinde sola yasla
                #RJUST() VS VAR MI OGREN
                print(f"| {'':<4} | {'':<19} | {'<<<'}{day_counter}. GUN SONU MALIYETI: {daily_cumulative_cost:.4f} >>> {current_day} Gun Sonu".ljust(110) + "|")
                print(separator)#gün sonu bilgileri kapatmak
                daily_cumulative_cost = 0 # Kumulatif maliyet sifirlaniyor
                #her günün maliyeitni ayrı hesaplamak için

            day_counter += 1#gün sayacını arttır
            current_day = row['Day']#mevcut günün bilgisini düncellemek
            #bir sonraki kontrol için gerkeli
            
            # Yeni gun basladiginda tablo basligini tekrar yazdir
            print(f"\n<<< {day_counter}. GUN BASLANGICI: {current_day} >>>")#yeni günü başlangıcını kullanıcıya göstermek

            print(header)#tablo başlığı
            print(separator)

        time.sleep(SLEEP_DURATION) # Her adimda bekle

        hour = index + 1#index sıfıran saat 1 den başlar o yüzden +1

        
        # Enerji dengelemesinden onceki Depolama Durumlarini kaydet
        prev_batt_soc = get_battery_state_of_charge()#pilin mevcut doluluk oranını almak
        #energy_balance fonksiyonundan önceki durumu kaydetmek için var
        prev_hydro_soc = get_hydrogen_state_of_charge() #

        # Girdi verilerini al
        current_pv_power = row[COL_PV] #güneş enerjisi üretimini almak
        #dataframeden PV sütun değerini okur
        current_wind_power = row[COL_WIND]#rüzgar enerjisi üretimini almak
        #df den wind sütun değerini alır
        current_consumption = row[COL_CONSUMPTION]
        current_spot_price = row[COL_SPOT_PRICE]
        
        # energy_balance fonksiyonunu calistir ve detayli sonuclari al
        balance_results = energy_balance(current_wind_power, current_pv_power, current_consumption)
        #enerji dengesini hesaplamak için var
        grid_import_kwh = balance_results['grid_import_kwh']
        #şebekeden alınan enerji miktarnı alır

        
        # Enerji dengelemesinden sonraki Depolama Durumlarini kaydet
        final_batt_soc = get_battery_state_of_charge()#değişimi hesaplmaka için var
        #pilin yeni doluluk oranını energy_balance sonrasında kyadetmek


        final_hydro_soc = get_hydrogen_state_of_charge()
        
        # Maliyetleri hesapla
        hourly_cost = calculate_hourly_cost(current_spot_price, energy_tariff, grid_import_kwh)
        #saatlik maliyet hesabı yapmak
        #şebeke alımının maliyetini belirlemek

        
        # Gunluk kumulatif maliyeti guncelle
        daily_cumulative_cost += hourly_cost
        # her saat için maliyeti toplar


        # Raporlama (Konsola yazdirm)
        time_str = row[COL_TIME].strftime('%Y-%m-%d %H:%M') if isinstance(row[COL_TIME], pd.Timestamp) else str(row[COL_TIME])
        #zaman bilgisini formatlamak için var
        #isinstance():objenin tipini kontrol eder
        #pd.Timestamp pandas zaman damgası tipi
        #eğet rimestampse formatla ,değilse stringe çevir
        #true durumunda zaman formatlı stringe çevir .strftime()
        #sırasıyla yıl ay gün saat dakika formatı
        #False durumu:
        #str(row[col_time])#objeyi stirnge çevirir
        #Timestamp değilse direkt string dönüşümü
        #SYNTAX= Ternary if statement=pythonun tek satırda if else yazma koşulu
        # value_if_true if condition else value_if_false

        
        print(#düzenli bir formatta yazdırır + tablo gibi durur
            f"| {hour:<4} | {time_str:<19} | "
            f"{prev_batt_soc:>13.2f}% | {final_batt_soc:>11.2f}% | "
            f"{prev_hydro_soc:>16.2f}% | {final_hydro_soc:>14.2f}% | "
            f"{hourly_cost:>17.4f} | {daily_cumulative_cost:>21.4f} |"
        )
        
        # Gecmis listelerine kaydet (Gorsellestirme icin)
        #matplotlib  kullanarak görselleştirme yapılacağı zaman için gerekli şuanlık işimiz yok

        battery_soc_history.append(final_batt_soc)
        hydrogen_soc_history.append(final_hydro_soc)
        import_history.append(grid_import_kwh)
        time_history.append(row[COL_TIME])
        #
        #


        # DETAYLI TAKIP LISTESINE (detailed_history_list) ekleme
        #O anki saate ait TÜM verileri (girdiler, sonuçlar, durumlar)
        #tek bir sözlük (dictionary) yapısında paketler.
        current_hour_data = {
            'Time': row[COL_TIME],
            'Day': row['Day'],
            # Girdiler (RE Uretim, Tuketim, Fiyat)
            'PV_Prod (kW)': current_pv_power,
            'Wind_Prod (kW)': current_wind_power,
            'Consumption (kW)': current_consumption,
            #consumption nasıl girdide=
            #
            'Spot_Price': current_spot_price,
            #spot price neden girdide
            #
            
            # Ciktilar/Aksiyonlar (Enerji Akis Yonleri)
            'Grid_Import (kW)': grid_import_kwh,
            'Batt_Charge_Input (kW)': balance_results['charged_battery_input'],
            'Batt_Discharge (kW)': balance_results['discharged_battery'],
            'H2_Charge_Input (kW)': balance_results['charged_hydrogen_input'],
            'H2_Discharge (kW)': balance_results['discharged_hydrogen'],
            # Durumlar (Final SOC, Maliyet)
            'Batt_SOC_Final (%)': final_batt_soc,
            'H2_SOC_Final (%)': final_hydro_soc,
            'Hourly_Cost': hourly_cost,
        }
        detailed_history_list.append(current_hour_data)
        
    # Sona kalan gun tamamlanma mesaji ve final gunluk maliyeti
    print(separator)
    print(f"| {'':<4} | {'':<19} | {'<<<'}{day_counter}. GUN SONU MALIYETI: {daily_cumulative_cost:.4f} >>> SIMULASYON SONU".ljust(110) + "|")
    print(separator)

    # Nihai simulasyon genel sonuclari


    #Tüm simülasyon süresi boyunca şebekeden çekilen (ithal edilen) toplam enerjinin maliyetini hesaplar.
    total_cumulative_energy_cost = calculate_total_cumulative_energy_cost(hourly_spot_prices, energy_tariff)
    #Nihai toplam maliyeti hesaplar. Bu, Enerji İthalat Maliyeti ve Global Pik Güç Maliyetinin toplamıdır.
    
    final_cost_with_peak = calculate_final_total_cost(
        spot_prices=hourly_spot_prices, 
        energy_tariff=energy_tariff, 
        peak_tariff=peak_tariff
    )

    print("\n--- NIHAI SIMULASYON GENEL SONUCLARI (TUM GUNLER DAHIL) ---")
    print(f"Toplam ENERJI ITHALAT Maliyeti: {total_cumulative_energy_cost:.2f} Para Birimi")
    print(f"GLOBAL Peak Guc Maliyeti ({grid_state['peak_power']:.2f} kW): {peak_tariff * grid_state['peak_power']:.2f} Para Birimi")
    print(f"NIHAI TOPLAM MALIYET: {final_cost_with_peak:.2f} Para Birimi")
    print(f"Son Pil Doluluk Orani: {battery_soc_history[-1]:.2f}%")
    print(f"Son Hidrojen Doluluk Orani: {hydrogen_soc_history[-1]:.2f}%")




    # DETAYLI DF'I OLUSTURMA VE GOSTERME
    print("\n--- DETAYLI SAATLIK SIMULASYON ANALIZI (PANDAS DATAFRAME) ---")
    df_detailed_results = pd.DataFrame(detailed_history_list)
    #detailed_history_list, her saatlik adımı detaylandıran veriyi içerir. DataFrame'e dönüştürülür.
    print(df_detailed_results)
    print(f"\nToplam {len(df_detailed_results)} saatlik detayli veri DataFrame'e kaydedildi.")



    
    # 5. KONTROL VE DOGRULAMA KISMI (Enerji Dengesi) 
    # ======================================================================
    
    # Bu kısım, enerji korunum yasasının simülasyonda sağlanıp sağlanmadığını kontrol eder.
    # Her saatlik adımda toplam enerji GİRDİSİ, toplam enerji ÇIKTISINA eşit olmalıdır.

    print("\n--- 5. KRITIK KONTROL: ENERJI DENGE DOGRULAMASI ---")
    print(" (Uretim + Grid Import + Depo Desarj) = (Tuketim + Depo Sarj Girisi) ")
    print(" (Bu kontrol, her saatlik adimda enerji akisinin tutarli olup olmadigini gosterir.)")
    
    # Girdileri (Kaynaklari) hesapla: Enerjinin sisteme geldigi tum yollar
    df_detailed_results['Total_Input'] = (
        df_detailed_results['PV_Prod (kW)'] + 
        df_detailed_results['Wind_Prod (kW)'] + 
        df_detailed_results['Grid_Import (kW)'] + 
        df_detailed_results['Batt_Discharge (kW)'] + # Depolamadan cikan enerji bir girdi sayilir
        df_detailed_results['H2_Discharge (kW)']
    )

    # Ciktilari (Kullanimlari) hesapla: Enerjinin sistemden ciktigi/kullanildigi tum yollar
    df_detailed_results['Total_Output'] = (
        df_detailed_results['Consumption (kW)'] + 
        df_detailed_results['Batt_Charge_Input (kW)'] + # Depoya giren ham enerji bir tuketim sayilir
        df_detailed_results['H2_Charge_Input (kW)']
    )
    
    # Farki hesapla (Farkin 0'a yakin olmasi beklenir)
    df_detailed_results['Balance_Check_Diff'] = df_detailed_results['Total_Input'] - df_detailed_results['Total_Output']

    # Ozet Kontrol Tablosu: Ilk 10 saati goster
    print("\n SAATLIK ENERJI DENGESI OZETI (kW) ")
    check_columns = ['Time', 'Total_Input', 'Total_Output', 'Balance_Check_Diff']
    
    # Tum saatler boyunca farkin mutlak degerlerinin toplami (Kontrol icin)
    total_difference = df_detailed_results['Balance_Check_Diff'].abs().sum()
    
    print(df_detailed_results[check_columns].head(10)) 
    
    print("\n NIHAI KONTROL SONUCU ")
    # Cok kucuk bir toleransla kontrol yap (Kayan nokta hatalarini dikkate alarak)
    if total_difference < 1e-4 * len(df_detailed_results): 
        print(f"Basarili! Tum simulasyon boyunca toplam fark (mutlak deger): {total_difference:.6f} kW")
        print("Enerji dengesi, hesaplama hassasiyet sinirlari icinde **tutarlidir** (Girdi yaklasik olarak Ciktiya esittir).")
    else:
        print(f"UYARI! Toplam enerji denge farki: {total_difference:.4f} kW.")
        print("Enerji akislarinizda bir tutarsizlik olabilir, lutfen `Balance_Check_Diff` sutununu kontrol edin.")
    
    # ======================================================================
    # 5. KONTROL VE DOGRULAMA KISMI SONU 
    # ======================================================================


else:
    print("HATA: Excel dosyasi bos veya okunamadi.")