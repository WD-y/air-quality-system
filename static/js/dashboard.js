/* 总览大屏只使用新版首页现有的数据接口。 */
Vue.createApp({
  data: () => ({
    d: null, f: null, city: AirApp.city(), favorites: viewer.favorites || [],
    group: viewer.audience || "普通市民", threshold: viewer.threshold || 101,
    error: "", forecastError: "", range: 72,
    fields: [
      ["humidity", "相对湿度", "%"], ["wind_speed", "风速", "m/s"],
      ["pressure", "气压", "hPa"], ["boundary_layer_height", "边界层高度", "m"],
    ],
  }),
  computed: {
    stale() {
      return Date.now() - Date.parse(this.d.updated_at.replace(" ", "T") + ":00+08:00") >= 7200000;
    },
    levelColor() {
      return this.ink(this.d.current);
    },
    goodRatio() {
      const {good_hours, records_7d} = this.d.summary;
      return records_7d ? Math.round(100 * good_hours / records_7d) + "%" : "—";
    },
    trendPeriod() {
      const times = this.d.trend.times;
      if (!times.length) return "";
      return times.slice(-this.range)[0].slice(5) + " ~ " + times.at(-1).slice(5);
    },
    extra() {
      return this.group !== "普通市民" ? "请关注敏感人群对空气变化的反应。" : "关注沿途空气变化，及时调整计划。";
    },
    travelWindow() {
      const {model, forecast} = this.f;
      if (!model.id) return "使用基线，暂无优选时段";
      if (model.improvement <= 0) return "预测未优于基线，暂无优选时段";
      const entries = forecast.times.map((t,i) => [t, forecast.aqi[i]])
        .filter(([t]) => +t.slice(6,8) >= 7 && +t.slice(6,8) <= 20)
        .sort((a,b) => a[1] - b[1]);
      if (!entries.length || entries[0][1] === entries.at(-1)[1]) return "预测变化不明显，暂无优选时段";
      const [time, aqi] = entries[0];
      return "预测较低时段 · " + time + " · AQI " + aqi;
    },
    weatherText() {
      const code = this.d.weather.weather_code;
      if (code === 0) return "晴";
      if (code === 1) return "晴间多云";
      if (code === 2) return "多云";
      if (code === 3) return "阴";
      if (code === 45 || code === 48) return "雾";
      if (code >= 51 && code <= 57) return "毛毛雨";
      if (code >= 61 && code <= 67) return "降雨";
      if (code >= 71 && code <= 77) return "降雪";
      if (code >= 80 && code <= 82) return "阵雨";
      if (code >= 85 && code <= 86) return "阵雪";
      if (code >= 95) return "雷阵雨";
      return "天气暂无";
    },
    windText() {
      if (this.d.weather.wind_direction == null) return "风向暂无";
      const degree = Number(this.d.weather.wind_direction);
      const names = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"];
      return names[Math.round(degree / 45) % 8] + "风";
    },
    weatherIcon() {
      const code = this.d.weather.weather_code;
      if (code == null) return "";
      if (this.weatherText.includes("雪")) {
        return '<svg viewBox="0 0 64 64" width="54" height="54" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" fill="none"><path d="M32 5v54M23 12l9 8 9-8M23 52l9-8 9 8M8 18l48 28M8 46l48-28M10 29l12-3-3-11M10 35l12 3-3 11M54 29l-12-3 3-11M54 35l-12 3 3 11"/></svg>';
      }
      if (code >= 51) {
        return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><path d="M19 39h26a8.5 8.5 0 001.2-16.9A12.5 12.5 0 0021.6 20 9.8 9.8 0 0019 39z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M24 47l-2 5M33 47l-2 5M42 47l-2 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
      }
      if (code >= 2) {
        return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><path d="M18 40h27a8.5 8.5 0 001.2-16.9A12.5 12.5 0 0020.6 21 9.8 9.8 0 0018 40z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M40 13.5a9 9 0 018.6 6.4" stroke="currentColor" stroke-width="2" stroke-linecap="round" opacity=".55"/></svg>';
      }
      return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><circle cx="32" cy="32" r="11" stroke="currentColor" stroke-width="2"/><path d="M32 8v7M32 49v7M8 32h7M49 32h7M15 15l5 5M44 44l5 5M49 15l-5 5M20 44l-5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
    },
  },
  mounted() {
    this.load();
    window.addEventListener("city-change", event => {
      this.city = event.detail;
      this.load();
    });
    window.addEventListener("data-synced", () => this.load());
  },
  methods: {
    go: AirApp.setCity,
    ink(item) {
      // 等级色用于色条和扇区，白底上的文字使用更深的同色系。
      return {"优":"#00826d","良":"#a96b00","轻度污染":"#c45c11","中度污染":"#c73f50",
              "重度污染":"#8152b4","严重污染":"#aa254f"}[item.level] || item.color;
    },
    async load() {
      const city = this.city;
      this.d = this.f = null;
      this.error = this.forecastError = "";
      if (!city) {
        this.error = "还没有城市数据，请先运行数据初始化。";
        return;
      }
      try {
        const result = await AirApp.api("/api/overview/", {city, hours:168});
        if (this.city !== city) return;
        this.d = result;
        this.$nextTick(this.draw);
        if (viewer.id !== "0") AirApp.post("/api/preferences/", {city}).catch(e => AirApp.toast(e.message));
      } catch (e) {
        if (this.city === city) this.error = e.message;
        return;
      }
      try {
        const result = await AirApp.api("/api/forecast/", {city, hours:24});
        if (this.city !== city) return;
        if (!result?.forecast?.times?.length) throw new Error("暂无预测数据，请稍后重试。");
        this.f = result;
        this.$nextTick(() => {
          if (this.$refs.future) Charts.forecast(this.$refs.future, result);
        });
      } catch (e) {
        if (this.city === city) this.forecastError = e.message;
      }
    },
    drawTrend() {
      const t = this.d.trend;
      const take = values => values.slice(-this.range);
      const sources = take(t.sources);
      const aqi = take(t.aqi);
      const series = [];
      for (const [key, label, color] of [
        ["archive","AQI · 监测归档","#058777"], ["open-meteo","AQI · 模型估算","#3875c0"]
      ]) {
        if (sources.includes(key)) series.push({
          name:label, color, data:aqi.map((v,i) => sources[i] === key ? v : null)
        });
      }
      series.push(
        {name:"PM2.5", color:"#e69332", data:take(t.pm2_5)},
        {name:"PM10", color:"#9271d4", data:take(t.pm10)}
      );
      Charts.line(this.$refs.trend, {times:take(t.times), series,
        grid:{top:this.$refs.trend.clientWidth < 420 ? 56 : 34}});
    },
    draw() {
      if (!this.d || !this.$refs.gauge) return;
      const {current, distribution, daily} = this.d;
      Charts.gauge(this.$refs.gauge, current.aqi, this.levelColor);
      this.drawTrend();
      const data = Object.entries(distribution)
        .filter(([,hours]) => hours > 0)
        .map(([name,value]) => ({name,value,color:Charts.LEVEL_COLORS[name]}));
      const pie = Charts.donut(this.$refs.distribution, {data});
      pie.setOption({series:[{radius:["51%","72%"],center:["33%","50%"],itemStyle:{borderColor:"#fff",borderWidth:2}}]});
      const colors = daily.aqi.map(x => x<=50 ? "#11ac8d" : x<=100 ? "#e6b233" :
        x<=150 ? "#e88b4a" : x<=200 ? "#e0555e" : x<=300 ? "#9271d4" : "#ab3557");
      const bar = Charts.bar(this.$refs.daily, {labels:daily.dates.map(date => date.slice(5)),values:daily.aqi,colors});
      bar.setOption({grid:{left:8,right:6,top:14}, xAxis:{axisLabel:{hideOverlap:true}}});
    },
  },
}).mount("#dashboardApp");
