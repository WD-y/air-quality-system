/* 预测页 */
(function () {
  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        horizon: 24,
        forecast: null,
        model: null,
        history: [],staff:viewer.staff,checks:[],
        loading: true,
        error: "",
        training: false,
      };
    },
    mounted() {
      this.load();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.load();
      });
      window.addEventListener("data-synced", () => this.load());
      window.addEventListener("resize", () => this.renderCharts());
    },
    computed: {
      oneHourR2() {
        if (!this.forecast || !this.forecast.metrics || !this.forecast.metrics.length) return "--";
        return this.forecast.metrics[0].r2;
      },
    },
    methods: {
      fmtMs(ms) {
        if (!ms) return "";
        if (ms < 1000) return ms + "ms";
        const s = ms / 1000;
        if (s < 60) return s.toFixed(1) + "s";
        const m = Math.floor(s / 60), sec = Math.floor(s % 60);
        return m + "m " + sec + "s";
      },
      async load() {
        const city = this.city;
        this.loading = true;
        this.error = "";
        this.forecast = this.model = null;
        this.history = [];
        this.checks = [];
        this.loadHistory();
        try {
          const result = await AirApp.api("/api/forecast/", { city, hours: 24 });
          if (city !== this.city) return;
          if (!result?.forecast?.times?.length) throw new Error("暂无预测数据，请稍后重试。");
          this.forecast = result;
          this.model = result.model;
          this.loading = false;
          this.$nextTick(() => this.renderCharts());
        } catch (error) {
          if (city !== this.city) return;
          this.error = error.message;
          this.loading = false;
        }
      },
      async loadHistory() {
        const city = this.city;
        try {
          const result = await AirApp.api("/api/forecast/history/", { city });
          if (city !== this.city) return;
          this.history = result.models || [];
          this.checks = result.checks || [];
        } catch (error) {
          if (city === this.city) AirApp.toast("预测记录暂时无法加载", "error");
        }
      },
      displayForecast() {
        if (!this.forecast) return null;
        const source = this.forecast.forecast;
        return {
          times: source.times.slice(0, this.horizon),
          aqi: source.aqi.slice(0, this.horizon),
          low: source.low.slice(0, this.horizon),
          high: source.high.slice(0, this.horizon),
        };
      },
      renderCharts() {
        if (!this.forecast) return;
        if (this.$refs.chart) {
          Charts.forecast(this.$refs.chart, {
            actual: this.forecast.actual,
            forecast: this.displayForecast(),
          });
        }
        if (this.$refs.metrics && this.model) {
          const metrics = this.forecast.metrics || [];
          Charts.line(this.$refs.metrics, {
            times: metrics.map((item) => item.horizon + "h"),
            unit: "AQI",
            series: [
              { name: "模型 MAE", data: metrics.map((item) => item.mae), color: "#00836d" },
              { name: "基线 MAE", data: metrics.map((item) => item.baseline_mae), color: "#ff9f43" },
            ],
          });
        }
        if (this.$refs.importance) {
          Charts.importance(this.$refs.importance, this.forecast.feature_importance || []);
        }
      },
      changeHorizon(value) {
        this.horizon = value;
        if(this.forecast)this.renderCharts();
      },
      async retrain() {
        if (this.training) return;
        this.training = true;
        AirApp.toast("正在训练 24 小时预测模型，请稍候...", "info");
        try {
          const result = await AirApp.post("/api/forecast/", { city: this.city, hours: 24 });
          AirApp.toast(result.detail + "，MAE " + result.mae, "success");
          await this.load();
        } catch (error) {
          AirApp.toast("训练失败：" + error.message, "error");
        } finally {
          this.training = false;
        }
      },
    },
  });
  app.mount("#forecastApp");
})();
