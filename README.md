<p align="center">
    <picture>
        <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/fastapi-startkit/xito/main/art/logo-dark.svg">
        <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/fastapi-startkit/xito/main/art/logo-light.svg">
        <img src="https://raw.githubusercontent.com/fastapi-startkit/xito/main/art/logo-light.svg" alt="FastAPI Startkit Xito" width="416">
    </picture>
</p>

<p align="center">
    <a href="https://github.com/fastapi-startkit/xito/blob/main/SETUP.md"><img src="https://img.shields.io/badge/codon-0.20.9-blue.svg" alt="Codon 0.20.9"></a>
    <a href="https://github.com/fastapi-startkit/xito/blob/main/SETUP.md#requirements"><img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey.svg" alt="Runs on macOS and Linux"></a>
    <a href="https://github.com/fastapi-startkit/xito/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT license"></a>
</p>

## Introduction

Xito (छिटो) means "fast" in Nepali. It is an async web framework with the API of [Starlette](https://www.starlette.io/), compiled to a native binary with [Codon](https://docs.exaloop.io/). It includes its own HTTP/1.1 server.

The package also has XitoAPI, which adds the API of [FastAPI](https://fastapi.tiangolo.com/): typed requests and responses, and `Depends`. The same `app.py` runs on Python during development and compiles to a binary for release.

In our load test on Linux, using one core each, Xito served 3.5 to 3.9 times as many requests per second as Starlette on Uvicorn, and 91 to 105% as many as Axum (Rust).

## Official Documentation

To compile an app with Xito, see the [setup guide](https://github.com/fastapi-startkit/xito/blob/main/SETUP.md).

An introduction to Xito, with the load test results, can be found on the [FastAPI Startkit website](https://fastapi-startkit.github.io/docs/xito).

## Contributing

Contributions are welcome. Please open an issue to discuss a change before sending a pull request. The setup guide explains how to [run the tests](https://github.com/fastapi-startkit/xito/blob/main/SETUP.md#running-the-tests).

## Code of Conduct

In order to ensure that the FastAPI Startkit community is welcoming to all, please treat fellow contributors with respect and maintain constructive, inclusive discussions across issues, pull requests, and community channels.

## Security Vulnerabilities

If you discover a security vulnerability within Xito, please report it privately via [GitHub Security Advisories](https://github.com/fastapi-startkit/xito/security/advisories/new) rather than opening a public issue. All security vulnerabilities will be promptly addressed.

## License

Xito is open-sourced software licensed under the [MIT license](https://github.com/fastapi-startkit/xito/blob/main/LICENSE).
