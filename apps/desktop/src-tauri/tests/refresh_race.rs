//! A renewal requested by the UI (/auth/refresh) and one started by the shell after a 401
//! must reach the server once: two renewals with the same refresh token make the server
//! revoke the whole session (refresh-token reuse detection).

use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use kiko_desktop_lib::api::{ApiClient, ApiRequest};
use kiko_desktop_lib::keychain::{MemoryStore, TokenStore};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;
use url::Url;

async fn fake_server(refreshes: Arc<AtomicUsize>) -> Url {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    tokio::spawn(async move {
        loop {
            let (mut socket, _) = listener.accept().await.unwrap();
            let refreshes = refreshes.clone();
            tokio::spawn(async move {
                let mut buffer = vec![0u8; 8192];
                let read = socket.read(&mut buffer).await.unwrap_or(0);
                let request = String::from_utf8_lossy(&buffer[..read]).to_string();
                let line = request.lines().next().unwrap_or_default().to_owned();
                let (status, extra, body) = if line.starts_with("POST /api/v1/auth/refresh") {
                    let n = refreshes.fetch_add(1, Ordering::SeqCst) + 1;
                    // Slow enough for the two renewals to overlap.
                    tokio::time::sleep(Duration::from_millis(150)).await;
                    (
                        "200 OK",
                        format!("Set-Cookie: agent_refresh_token=rotated{n}; HttpOnly; Path=/api/v1/auth\r\n"),
                        format!("{{\"access_token\":\"access{n}\",\"token_type\":\"bearer\"}}"),
                    )
                } else if request.contains("Authorization: Bearer access")
                    || request.contains("authorization: Bearer access")
                {
                    ("200 OK", String::new(), "[]".to_owned())
                } else {
                    (
                        "401 Unauthorized",
                        String::new(),
                        "{\"detail\":\"no\"}".to_owned(),
                    )
                };
                let response = format!(
                    "HTTP/1.1 {status}\r\nContent-Type: application/json\r\n{extra}Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = socket.write_all(response.as_bytes()).await;
            });
        }
    });
    Url::parse(&format!("http://{address}")).unwrap()
}

fn request(method: &str, path: &str) -> ApiRequest {
    serde_json::from_value(serde_json::json!({"method": method, "path": path})).unwrap()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn ui_and_shell_renewals_reach_the_server_once() {
    let refreshes = Arc::new(AtomicUsize::new(0));
    let base = fake_server(refreshes.clone()).await;
    let store = MemoryStore::default();
    let account = base.origin().ascii_serialization();
    store.store(&account, "original").unwrap();
    let client = Arc::new(ApiClient::new(base, Box::new(store), "test").unwrap());

    // Shell path: a business request answers 401, so the shell renews and retries.
    let shell = {
        let client = client.clone();
        tokio::spawn(async move {
            client
                .request(request("GET", "/api/v1/notifications"))
                .await
        })
    };
    tokio::time::sleep(Duration::from_millis(20)).await;
    // UI path: the page renews by calling /auth/refresh itself.
    let ui = {
        let client = client.clone();
        tokio::spawn(async move {
            client
                .request(request("POST", "/api/v1/auth/refresh"))
                .await
        })
    };
    let shell = shell.await.unwrap().unwrap();
    let ui = ui.await.unwrap().unwrap();

    assert_eq!(shell.status, 200, "shell retry succeeds after renewal");
    assert_eq!(ui.status, 200, "UI renewal reports success");
    assert_eq!(
        refreshes.load(Ordering::SeqCst),
        1,
        "one renewal reached the server"
    );
}
