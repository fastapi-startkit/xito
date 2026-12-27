// The benchmark routes on Axum (Tokio + Hyper).
// Usage: axum-baseline PORT THREADS   (THREADS = 1 uses Tokio's single-thread runtime)
use axum::{extract::Path, routing::{get, post}, Json, Router};
use serde::Serialize;
use serde_json::Value;

#[derive(Serialize)]
struct Hello { hello: &'static str }

#[derive(Serialize)]
struct Item { id: i64 }

#[derive(Serialize)]
struct Work { x: i64 }

async fn hello() -> Json<Hello> { Json(Hello { hello: "world" }) }
async fn item(Path(id): Path<i64>) -> Json<Item> { Json(Item { id }) }
async fn echo(Json(body): Json<Value>) -> Json<Value> { Json(body) }

async fn work(Path(n): Path<i64>) -> Json<Work> {
    let mut x: i64 = 0;
    for i in 0..n {
        x = (x * 1103515245 + 12345 + i) % 2147483648;
    }
    Json(Work { x })
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let port: u16 = args[1].parse().unwrap();
    let threads: usize = args[2].parse().unwrap();
    let mut builder = if threads == 1 {
        tokio::runtime::Builder::new_current_thread()
    } else {
        let mut b = tokio::runtime::Builder::new_multi_thread();
        b.worker_threads(threads);
        b
    };
    builder.enable_all().build().unwrap().block_on(async move {
        let app = Router::new()
            .route("/", get(hello))
            .route("/items/{id}", get(item))
            .route("/work/{n}", get(work))
            .route("/echo", post(echo));
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await.unwrap();
        axum::serve(axum::serve::ListenerExt::tap_io(listener, |s| { let _ = s.set_nodelay(true); }), app)
            .await
            .unwrap();
    });
}
