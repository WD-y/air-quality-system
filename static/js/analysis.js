/* 数据分析页 */
(function () {
  let compareRequest = 0;
  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        names:AirApp.cities,
        selected:[...new Set([AirApp.city(),"上海","广州","北京"])].filter(x=>AirApp.cities.includes(x)).slice(0,3),
        metric: "aqi",
        comparison: null,
        compareError: "",
        analysisError: "",
        days: 30,
        loading: true,
        correlation: {},
        pattern: {},
        scatterData: {},
        quality: {},
      };
    },
    computed: {
      series() {
        return (this.comparison || []).filter(s => s[this.metric]?.some(Number.isFinite));
      },
      missingCities() {
        return this.selected.filter(city => !this.series.some(s => s.city === city));
      },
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
    watch: {
      series: { flush: "post", handler: "drawComparison" },
    },
    mounted() {
      this.load();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.selected=[...new Set([this.city,...this.selected.slice(1)])];
        this.load();
      });
      window.addEventListener("data-synced", () => this.load());
      window.addEventListener("resize", () => this.renderAll());
    },
    methods: {
      async compare() {
        const request = ++compareRequest;
        this.compareError = "";
        this.comparison = null;
        if (!this.selected.length) return;
        try {
          const result = await AirApp.api("/api/compare/", {
            cities: this.selected.join(","), hours: this.days * 24,
          });
          if (request === compareRequest) this.comparison = Vue.markRaw(result.series);
        } catch (error) {
          if (request === compareRequest) this.compareError = "对比数据加载失败，请重试。";
        }
      },
      drawComparison() {
        if (!this.$refs.compare) return;
        const times = [...new Set(this.series.flatMap(s => s.times))].sort();
        const colors = ["#008474", "#487cdd", "#ea8945", "#9655b3", "#a25155", "#5f7389"];
        Charts.line(this.$refs.compare, {
          times,
          unit: this.metric === "aqi" ? "AQI" : "μg/m³",
          series: this.series.map(s => {
            const values = new Map(s.times.map((t, i) => [t, s[this.metric][i]]));
            return {name: s.city, color: colors[this.selected.indexOf(s.city)], data: times.map(t => values.get(t) ?? null)};
          }),
        });
      },
      async load() {
        this.compare();
        this.loading = true;
        this.analysisError = "";
        const params = { city: this.city, days: this.days };
        try {
          const [correlation, pattern, scatterData, quality] = await Promise.all([
            AirApp.api("/api/analysis/correlation/", params).catch(()=>({})),
            AirApp.api("/api/analysis/pattern/", params),
            AirApp.api("/api/analysis/scatter/", params).catch(()=>({})),
            AirApp.api("/api/analysis/quality/", params),
          ]);
          if(params.city!==this.city||params.days!==this.days)return;
          this.correlation = correlation;
          this.pattern = pattern;
          this.scatterData = scatterData;
          this.quality = quality;
          this.loading = false;
          this.$nextTick(() => this.renderAll());
        } catch (error) {
          if (params.city !== this.city || params.days !== this.days) return;
          this.correlation = this.pattern = this.quality = this.scatterData = {};
          this.analysisError = error.message;
          this.loading = false;
        }
      },
      renderAll() {
        if (!this.correlation) return;
        if (this.$refs.heatmap && this.correlation.labels) {
          Charts.heatmap(this.$refs.heatmap, {
            labels: this.correlation.labels,
            values: this.correlation.values,
          });
        }
        if (this.$refs.hourly && this.pattern.hourly) {
          Charts.line(this.$refs.hourly, {
            times: this.pattern.hourly.hours,
            series: [{ name: "平均 AQI", data: this.pattern.hourly.aqi, color: "#05877a" }],
          });
        }
        if (this.$refs.weekly && this.pattern.weekly) {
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
        if (this.$refs.scatter && this.scatterData.points) {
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
  app.use(ElementPlus);
  app.mount("#analysisApp");
})();
