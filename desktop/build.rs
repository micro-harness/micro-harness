fn main() {
    #[cfg(windows)]
    {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("assets/icon.ico");
        res.set("ProductName", "ZeroHarness");
        res.set("FileDescription", "ZeroHarness Desktop");
        res.set("CompanyName", "ZeroHarness-AI (TrixSec)");
        res.compile().expect("Failed to compile Windows resources");
    }
}
