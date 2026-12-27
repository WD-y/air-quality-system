/* 数据管理页 */
(function () {
  let recordsRequest = 0;
  const app = Vue.createApp({
    data() {
      return {
        city: AirApp.city(),
        cities: [],
        syncDays: 30, staff:viewer.staff, stats: null, progress:"",
        logsFailed: false,
        qualityFailed: false,
        failedPage: null,
        fetching: false,
        syncing: false,
        syncResults: [],
        quality: null,
        logs: [],
        records: [],
        total: 0,
        page: 1,
        pageSize: 15,
        level: "",
        levels: [
          { label: "全部", value: "" },
          { label: "优", value: "优" },
          { label: "良", value: "良" },
          { label: "轻度", value: "轻度污染" },
          { label: "中度", value: "中度污染" },
          { label: "重度", value: "重度污染" },
        ],
      };
    },
    computed: {
      totalPages() {
        return Math.max(1, Math.ceil(this.total / this.pageSize));
      },
    },
    mounted() {
      this.loadAll();
      this.loadCities();
      window.addEventListener("city-change", (event) => {
        this.city = event.detail;
        this.syncResults = [];
        this.page = 1;
        this.loadAll();
      });
      window.addEventListener("data-synced", () => this.loadAll());
    },
    methods: {
      async loadCities() {
        try {
          const result = await AirApp.api("/api/cities/");
          this.cities = result.cities || [];
        } catch (error) {
          this.cities = [];
        }
      },
      async removeCity(name) {
        if (!confirm("确定要撤销城市「" + name + "」的采集与预测吗？（软删除，数据保留）")) return;
        try {
          await AirApp.post("/api/cities/remove/", { city: name });
          AirApp.toast("已撤销城市「" + name + "」", "success");
          await this.loadCities();
          if (this.city === name) {
            this.city = this.cities[0]?.name || "北京";
            window.dispatchEvent(new CustomEvent("city-change", { detail: this.city }));
          }
        } catch (error) {
          AirApp.toast("撤销失败：" + error.message, "error");
        }
      },
      async loadAll() {
        await Promise.all([this.loadQuality(), this.loadLogs(), this.loadRecords(1)]);
      },
      async loadQuality() {
        const city = this.city;
        this.quality = null;
        this.qualityFailed = false;
        try {
          const result = await AirApp.api("/api/analysis/quality/", { city, days: 30 });
          if (city === this.city) this.quality = result;
        } catch (error) {
          if (city === this.city) this.qualityFailed = true;
        }
      },
      async loadLogs() {
        this.logsFailed = false;
        try {
          const result = await AirApp.api("/api/sync/logs/");
          this.stats = result;
          this.logs = result.logs || [];
        } catch (error) {
          this.logsFailed = true;
          this.stats = null;
          this.logs = [];
        }
      },
      async loadRecords(page) {
        const request = ++recordsRequest;
        this.fetching = true;
        this.failedPage = null;
        this.records = [];
        try {
          const result = await AirApp.api("/api/records/", {
            city: this.city,
            page: page,
            page_size: this.pageSize,
            level: this.level,
          });
          if (request !== recordsRequest) return;
          this.records = result.rows || [];
          this.total = result.total || 0;
          this.page = result.page || 1;
        } catch (error) {
          if (request !== recordsRequest) return;
          this.failedPage = page;
          this.total = 0;
          this.page = 1;
        } finally {
          if (request === recordsRequest) this.fetching = false;
        }
      },
      changeLevel(value) {
        this.level = value;
        this.loadRecords(1);
      },
      async sync(allCities,kind="weather") {
        if (this.syncing) return;
        this.syncing = true;this.progress="正在启动";
        AirApp.toast(
          allCities ? "正在采集全部城市近 " + this.syncDays + " 天数据..." : "正在采集 " + this.city + " 数据...",
          "info"
        );
        try {
          await AirApp.post("/api/sync/", {kind,
            days: this.syncDays,
            cities: allCities ? [] : [this.city],
          });
          let result;
          do{
            await new Promise(resolve=>setTimeout(resolve,1000));
            result=await AirApp.api("/api/sync/");
            this.progress=result.progress+" / "+result.total;
          }while(result.running);
          this.syncResults=result.results;
          if(result.error)throw new Error(result.error);
          const failed=this.syncResults.filter(r=>r.skipped||r.error).length;
          const total = this.syncResults.reduce((sum, item) => sum + (item.records || 0), 0);
          AirApp.toast("写入 "+total+" 条，失败 "+failed+" 项",failed?"error":"success");
          window.dispatchEvent(new CustomEvent("data-synced", { detail: this.city }));
        } catch (error) {
          AirApp.toast("采集失败：" + error.message, "error");
        } finally {
          this.syncing = false;
        }
      },
      levelColor(level) {
        return Charts.LEVEL_COLORS[level] || "#7a90ad";
      },
    },
  });
  app.mount("#dataApp");
})();
