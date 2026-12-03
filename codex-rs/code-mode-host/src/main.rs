use clap::Parser;
use tracing_subscriber::Layer;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::util::SubscriberInitExt;

#[derive(Debug, Parser)]
struct Cli {
    #[arg(
        long,
        hide = true,
        conflicts_with_all = ["listen", "otel_trace_listen", "otel_trace_exporter"]
    )]
    codex_ui_plugin_process: bool,

    /// gRPC endpoint: `grpc+stdio://` (aliases `stdio` and `stdio://`) or `grpc://IP:PORT`.
    #[arg(
        long,
        value_name = "URL",
        default_value = codex_code_mode_host::DEFAULT_LISTEN_URL
    )]
    listen: String,

    /// Legacy OTLP trace endpoint; accepted for compatibility and ignored.
    #[arg(long, value_name = "URL")]
    otel_trace_listen: Option<String>,

    /// Legacy OTLP trace exporter; accepted for compatibility and ignored.
    #[arg(long, value_name = "URL", conflicts_with = "otel_trace_listen")]
    otel_trace_exporter: Option<String>,
}

#[tokio::main(flavor = "current_thread")]
async fn run(cli: Cli) -> anyhow::Result<()> {
    if cli.otel_trace_listen.is_some() || cli.otel_trace_exporter.is_some() {
        eprintln!("OTEL trace export is disabled in this build; ignoring trace exporter options");
    }
    tracing_subscriber::registry()
        .with(
            tracing_subscriber::fmt::layer()
                .with_writer(std::io::stderr)
                .with_ansi(false)
                .with_filter(tracing_subscriber::filter::LevelFilter::INFO),
        )
        .init();
    tracing::info_span!(
        "code_mode_host.startup",
        otel.name = "code_mode_host.startup"
    )
    .in_scope(|| {});

    codex_code_mode_host::run_main(&cli.listen).await
}

fn main() -> anyhow::Result<()> {
    let cli = Cli::parse();
    if cli.codex_ui_plugin_process {
        return codex_code_mode_runtime::run_ui_sandbox().map_err(Into::into);
    }
    run(cli)
}
