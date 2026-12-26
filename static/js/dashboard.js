/* 总览大屏 */
(function () {
  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        data: { data_range: { start: "", end: "", hours: 0 }, summary: {}, current: {}, pollutants: [], weather: {}, updated_at: "", ranking: [] },
        forecast: { forecast: { times: [], peak_level: {} }, model: {} },
        loading: true,
        error: "",
        forecastLoading: true,
        forecastError: "",
        trendRange: 72,
      };
    },
    computed: {
      weatherText() {
        const code = this.data && this.data.weather ? this.data.weather.weather_code : 0;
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
        return "多云";
      },
      windText() {
        const degree = this.data && this.data.weather ? Number(this.data.weather.wind_direction) : 0;
        const names = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"];
        return names[Math.round(degree / 45) % 8] + "风";
      },
      weatherIcon() {
        const code = this.data && this.data.weather ? this.data.weather.weather_code : 0;
        if (code >= 51) {
          return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><path d="M19 39h26a8.5 8.5 0 001.2-16.9A12.5 12.5 0 0021.6 20 9.8 9.8 0 0019 39z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M24 47l-2 5M33 47l-2 5M42 47l-2 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
        }
        if (code >= 2) {
          return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><path d="M18 40h27a8.5 8.5 0 001.2-16.9A12.5 12.5 0 0020.6 21 9.8 9.8 0 0018 40z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M40 13.5a9 9 0 018.6 6.4" stroke="currentColor" stroke-width="2" stroke-linecap="round" opacity=".55"/></svg>';
        }
        return '<svg viewBox="0 0 64 64" width="54" height="54" fill="none"><circle cx="32" cy="32" r="11" stroke="currentColor" stroke-width="2"/><path d="M32 8v7M32 49v7M8 32h7M49 32h7M15 15l5 5M44 44l5 5M49 15l-5 5M20 44l-5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
      },
      goodRatio() {
        if (!this.data || !this.data.summary.records_7d) return 0;
        return Math.round((this.data.summary.good_hours / this.data.summary.records_7d) * 100);
      },
    },
    mounted() {
      this.load();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.load();
      });
      window.addEventListener("data-synced", () => this.load());
      window.addEventListener("resize", () => this.renderAll());
    },
    methods: {
      async load() {
        this.loading = true;
        this.error = "";
        try {
          const data = await AirApp.api("/api/overview/", { city: this.city, hours: 168 });
          this.data = data;
          this.loading = false;
          this.$nextTick(() => this.renderAll());
        } catch (error) {
          this.error = error.message;
          this.loading = false;
        }
        this.loadForecast();
      },
      async loadForecast() {
        this.forecastLoading = true;
        this.forecastError = "";
        try {
          const data = await AirApp.api("/api/forecast/", { city: this.city, hours: 24 });
          this.forecast = data;
          this.forecastLoading = false;
          this.$nextTick(() => {
            if (this.$refs.forecastChart) {
              Charts.forecast(this.$refs.forecastChart, data);
            }
          });
        } catch (error) {
          this.forecastError = /样本/.test(error.message) ? "该城市暂无预测模型（历史数据不足 200 条）" : error.message;
          this.forecastLoading = false;
        }
      },
      renderAll() {
        if (!this.data) return;
        if (this.$refs.gauge) {
          Charts.gauge(this.$refs.gauge, this.data.current.aqi, this.data.current.color);
        }
        this.renderTrend();
        this.renderDistribution();
        this.renderDaily();
      },
      renderTrend() {
        if (!this.data || !this.$refs.trend) return;
        const range = this.trendRange;
        const trend = this.data.trend;
        Charts.line(this.$refs.trend, {
          times: trend.times.slice(-range),
          series: [
            { name: "AQI", data: trend.aqi.slice(-range), color: "#3ddcff" },
            { name: "PM2.5", data: trend.pm2_5.slice(-range), color: "#ffc861" },
            { name: "PM10", data: trend.pm10.slice(-range), color: "#b37feb" },
          ],
        });
      },
      renderDistribution() {
        if (!this.$refs.distribution || !this.data) return;
        const colors = Charts.LEVEL_COLORS;
        const items = Object.keys(this.data.distribution)
          .map((name) => ({ name: name, value: this.data.distribution[name], color: colors[name] || "#3ddcff" }))
          .filter((item) => item.value > 0);
        Charts.donut(this.$refs.distribution, { data: items });
      },
      renderDaily() {
        if (!this.$refs.daily || !this.data) return;
        const daily = this.data.daily;
        const colors = daily.aqi.map((value) => {
          if (value <= 50) return Charts.LEVEL_COLORS["优"];
          if (value <= 100) return Charts.LEVEL_COLORS["良"];
          if (value <= 150) return Charts.LEVEL_COLORS["轻度污染"];
          if (value <= 200) return Charts.LEVEL_COLORS["中度污染"];
          return Charts.LEVEL_COLORS["重度污染"];
        });
        Charts.bar(this.$refs.daily, { labels: daily.dates, values: daily.aqi, colors: colors, unit: "AQI" });
      },
      changeRange(value) {
        this.trendRange = value;
        this.renderTrend();
      },
      switchCity(name) {
        const select = document.getElementById("citySelect");
        if (select) select.value = name;
        AirApp.setCity(name);
      },
    },
  });
  app.mount("#dashboardApp");
})();
