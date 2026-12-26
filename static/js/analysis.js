/* 数据分析页 */
(function () {
  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        days: 30,
        loading: true,
        correlation: {},
        pattern: {},
        scatterData: {},
        quality: {},
      };
    },
    computed: {
      topFactor() {
        if (!this.correlation || !this.correlation.labels) return { name: "", value: "" };
        const labels = this.correlation.labels;
        const index = labels.indexOf("AQI");
        if (index === -1) return { name: "", value: "" };
        const weatherLabels = ["气温", "湿度", "气压", "风速", "降水"];
        let best = { name: "", value: 0, abs: 0 };
        this.correlation.values[index].forEach((value, column) => {
          if (column === index || value === null) return;
          if (!weatherLabels.includes(labels[column])) return;
          if (Math.abs(value) > best.abs) {
            best = { name: labels[column], value: value, abs: Math.abs(value) };
          }
        });
        return best;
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
        try {
          const params = { city: this.city, days: this.days };
          const [correlation, pattern, scatterData, quality] = await Promise.all([
            AirApp.api("/api/analysis/correlation/", params),
            AirApp.api("/api/analysis/pattern/", params),
            AirApp.api("/api/analysis/scatter/", params),
            AirApp.api("/api/analysis/quality/", params),
          ]);
          this.correlation = correlation;
          this.pattern = pattern;
          this.scatterData = scatterData;
          this.quality = quality;
          this.loading = false;
          this.$nextTick(() => this.renderAll());
        } catch (error) {
          AirApp.toast(error.message, "error");
          this.loading = false;
        }
      },
      renderAll() {
        if (!this.correlation) return;
        if (this.$refs.heatmap) {
          Charts.heatmap(this.$refs.heatmap, {
            labels: this.correlation.labels,
            values: this.correlation.values,
          });
        }
        if (this.$refs.hourly && this.pattern) {
          Charts.line(this.$refs.hourly, {
            times: this.pattern.hourly.hours,
            series: [{ name: "平均 AQI", data: this.pattern.hourly.aqi, color: "#3ddcff" }],
          });
        }
        if (this.$refs.weekly && this.pattern) {
          const values = this.pattern.weekly.aqi;
          Charts.bar(this.$refs.weekly, {
            labels: this.pattern.weekly.labels,
            values: values,
            colors: values.map((value) => {
              if (value <= 50) return Charts.LEVEL_COLORS["优"];
              if (value <= 100) return Charts.LEVEL_COLORS["良"];
              if (value <= 150) return Charts.LEVEL_COLORS["轻度污染"];
              return Charts.LEVEL_COLORS["中度污染"];
            }),
            unit: "AQI",
            barWidth: 24,
          });
        }
        if (this.$refs.scatter && this.scatterData) {
          Charts.scatter(this.$refs.scatter, {
            points: this.scatterData.points,
            xName: "风速 (m/s)",
            yName: "PM2.5 (μg/m³)",
          });
        }
        if (this.$refs.calendar && this.pattern) {
          Charts.calendar(this.$refs.calendar, { days: this.pattern.calendar });
        }
      },
      changeDays(value) {
        this.days = value;
        this.load();
      },
    },
  });
  app.mount("#analysisApp");
})();
