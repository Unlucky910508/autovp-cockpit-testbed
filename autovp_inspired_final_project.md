# 期末專案說明：AutoVP-inspired 智慧座艙系統中的資源干擾與隔離分析

## 專案題目

**AutoVP-inspired 智慧座艙系統中的資源干擾與隔離分析**

英文題目可以寫成：

**Resource Interference Analysis in an AutoVP-inspired Intelligent Cockpit System**

---

## 專案核心想法

現代智慧車正逐漸從傳統分散式 ECU 架構，往 centralized / domain-controller / zonal architecture 發展。這樣做可以降低 ECU 數量、簡化線束、降低成本，也讓軟體更新、跨功能整合和平台化開發更容易。

但是，當越來越多智慧座艙功能被集中部署在同一個運算平台上時，不同 criticality 的 workload 可能會互相干擾。例如，儀表板顯示需要穩定更新，但影音播放、乘客娛樂、背景下載或 App 更新可能會大量使用 CPU、memory、I/O 或 network，進而影響儀表板的 latency、jitter 或 FPS。

因此，我們的專案會參考 NSDI 2024 的 **Towards Intelligent Automobile Cockpit via A New Container Architecture (AutoVP)**，建立一個簡化版的 **AutoVP-inspired Linux container testbed**。我們不完整重現 AutoVP 的 embedded Android SoC + MCU 硬體，而是把 AutoVP 中的 MCU-side function 和 SoC-side cockpit subsystems 映射成一般 Linux containers，讓它可以在一般電腦上實作與量測。

---

## 我們會實作什麼？

我們會建立五個 containers，分別模擬 AutoVP-style 智慧座艙中的不同 subsystem。

| Container | 模擬角色 | 對應 AutoVP 概念 |
|---|---|---|
| **MCU-side Vehicle Service** | 產生車輛訊號、處理簡化 vehicle-side command | MCU / vehicle bus side |
| **Instrument Cluster** | 駕駛前方儀表板，顯示車速、轉速、檔位、警示等資訊 | Digital instrumentation / Instrument Cluster |
| **IVI** | 主車機系統，例如導航、影音、藍牙、Wi-Fi、網路服務 | In-Vehicle Infotainment |
| **Central Control / Vehicle Settings** | 空調、座椅、車輛設定、中控控制命令 | In-vehicle controls / central control system |
| **Passenger Entertainment / Background App** | 乘客娛樂、背景下載、App 更新、第三方 App | Entertainment functions / non-critical cockpit apps |

---

## 各 Container 的功能說明

### 1. MCU-side Vehicle Service

這個 container 模擬 AutoVP 中 MCU / vehicle bus side 的簡化角色。

它負責週期性 publish 車輛狀態，例如：

```text
speed
RPM
gear
brake
steering angle
battery
cabin temperature
```

同時，它也會接收來自 **Central Control / Vehicle Settings** container 的控制命令，例如：

```text
set AC temperature
set fan speed
set seat heater
change drive mode
```

接收到命令後，它會更新內部的 simulated vehicle state。因此，這個 container 代表的是簡化版的 MCU-side vehicle service，而不是 AutoVP 原本真的將 MCU 做成 container。

---

### 2. Instrument Cluster

這個 container 對應到 AutoVP 中的 digital instrumentation / instrument display subsystem。

它會訂閱 MCU-side Vehicle Service 發出的 vehicle states，並週期性更新駕駛前方的儀表板資訊，例如：

```text
speed
RPM
gear
battery
warning state
```

這是我們主要要保護的 latency-sensitive workload。因此，我們會記錄它的：

```text
latency
jitter
FPS
frame interval
deadline miss rate
```

---

### 3. IVI

IVI 是 In-Vehicle Infotainment，對應到 AutoVP 中的 infotainment subsystem。

它用來模擬主車機功能，例如：

```text
navigation
media playback
Bluetooth
Wi-Fi
network services
```

它也可以訂閱部分 vehicle states，例如 speed、gear 或 battery，因為真實 IVI 系統通常也會使用車輛狀態資訊來調整顯示內容或功能行為。

---

### 4. Central Control / Vehicle Settings

這個 container 對應到 AutoVP 中提到的 in-vehicle controls / central control system。

它模擬中控螢幕上的車輛控制與設定功能，例如：

```text
air conditioning
fan speed
seat heater
door lock
light control
drive mode setting
```

它會讀取 cabin temperature、battery 或 gear 等 vehicle states，也會把 AC temperature、fan speed 或 seat heater command 發送回 MCU-side Vehicle Service，模擬 cockpit subsystem 對 vehicle-side controller 的 request。

---

### 5. Passenger Entertainment / Background App

這個 container 對應到 AutoVP 中的 entertainment functions、passenger entertainment 或其他 non-critical cockpit apps。

它可以模擬：

```text
passenger video
background download
app update
third-party application
```

在實驗中，這個 container 會作為低 criticality 但資源密集的 workload，產生：

```text
CPU pressure
memory pressure
I/O pressure
network pressure
```

用來觀察是否會干擾 Instrument Cluster 這類 latency-sensitive workload。

---

## Container 之間如何溝通？

我們會用 **MQTT 或 vCAN** 來模擬車內訊號流動。

### Vehicle states

**MCU-side Vehicle Service** 會 publish 車輛狀態，例如：

```text
speed
RPM
gear
brake
steering angle
battery
cabin temperature
```

其他 containers 會根據需求 subscribe：

```text
Instrument Cluster 讀取 speed、RPM、gear、warning state
IVI 讀取 speed、battery、gear 等資訊
Central Control 讀取 cabin temperature、battery、gear 等狀態
```

### Control commands

**Central Control / Vehicle Settings** 會送出控制命令回 MCU-side Vehicle Service，例如：

```text
set AC temperature
set fan speed
set seat heater
change drive mode
```

這樣整個系統就不只是幾個 container 搶資源，而是模擬智慧座艙中多個 subsystem 共享車輛狀態、互相溝通，並共同部署在同一個 SoC-like platform 上的情境。

---

## Evaluation 設計

### Evaluation Goal

我們的目標是評估在 AutoVP-inspired 的智慧座艙架構中，低 criticality 或資源密集的 cockpit workload 是否會干擾比較 latency-sensitive 的 Instrument Cluster workload。

---

### Protected Workload

主要保護對象是 **Instrument Cluster container**。

它會週期性接收 MCU-side Vehicle Service 發出的 vehicle states，並更新駕駛前方的儀表板資訊。

我們會量測：

```text
average latency
tail latency
jitter
FPS
frame interval
deadline miss rate
```

---

### Potential Interfering Workloads

主要可能造成干擾的 workloads 包含：

#### IVI

IVI 代表正常的主車機功能，例如：

```text
navigation
media playback
network services
```

#### Passenger Entertainment / Background App

Passenger Entertainment / Background App 代表乘客娛樂、背景下載、App 更新或第三方應用。

在實驗中，它會產生：

```text
CPU pressure
memory pressure
I/O pressure
network pressure
```

用來觀察是否會影響 Instrument Cluster 的穩定性。

---

## 測試情境

### Scenario 1：Baseline

只執行：

```text
MCU-side Vehicle Service
Instrument Cluster
```

目的：量測沒有其他 cockpit workload 干擾時的基準表現。

---

### Scenario 2：Normal Cockpit Scenario

同時執行：

```text
Instrument Cluster
IVI
Central Control / Vehicle Settings
```

目的：模擬一般智慧座艙中多個 subsystem 正常共存的情況。

---

### Scenario 3：Heavy Workload Scenario

加入：

```text
Passenger Entertainment / Background App
```

並產生：

```text
CPU pressure
memory pressure
I/O pressure
network pressure
```

目的：模擬乘客娛樂、背景下載、系統更新或第三方 app 造成高資源使用的情況。

---

### Scenario 4：Isolation Scenario

透過以下方式對 IVI 和 Passenger Entertainment / Background App 這類低 criticality workload 進行限制：

```text
cgroup
CPU quota
memory limit
cpuset
```

目的：觀察基本 resource isolation 是否能降低對 Instrument Cluster 的干擾。

---

## 分析方式

透過上述情境，我們可以比較不同負載下 Instrument Cluster 的 timing behavior，包含：

```text
平均 latency
tail latency
jitter
FPS 變化
deadline miss rate
```

最後，我們會初步分析：

```text
不同資源壓力對 Instrument Cluster 的影響
cgroup-based resource isolation 是否能改善 latency-sensitive cockpit workload 的穩定性
```

---

## 這個專案的重點

這個專案不是要完整重現 AutoVP，也不是要做出真正車規等級的智慧座艙系統。

它的重點是：

1. 研究 AutoVP 的智慧座艙 containerized architecture。
2. 將 AutoVP 的 MCU-side 和 SoC-side subsystem 映射成可執行的 Linux containers。
3. 建立一個簡化但可重現的 cockpit testbed。
4. 分析低 criticality workload 是否會干擾 Instrument Cluster。
5. 初步評估 cgroup / cpuset 這類 isolation mechanism 是否能改善穩定性。

一句話總結：

> 我們會基於 AutoVP 的智慧座艙架構，實作一個簡化版 Linux container prototype，模擬 MCU-side vehicle service、Instrument Cluster、IVI、Central Control 和 Passenger Entertainment 等 subsystem，並分析低 criticality workload 對 Instrument Cluster 的資源干擾，以及基本 isolation 方法是否能降低影響。
