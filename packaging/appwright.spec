Name:           appwright
Version:        0.3.0
Release:        1%{?dist}
Summary:        See, edit and remove the programs in your menu
License:        GPL-3.0-or-later
URL:            https://github.com/sad2em/appwright
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  python3-devel python3-setuptools pyproject-rpm-macros
Requires:       python3-gobject gtk4 polkit

%description
One list for programs from your distribution, Flatpak, Snap, AppImage and custom launchers.

%prep
%autosetup
%generate_buildrequires
%pyproject_buildrequires
%build
%pyproject_wheel
%install
%pyproject_install
install -Dm644 data/io.github.appwright.Appwright.desktop -t %{buildroot}%{_datadir}/applications/
install -Dm644 data/io.github.appwright.Appwright.metainfo.xml -t %{buildroot}%{_metainfodir}/
install -Dm644 data/io.github.appwright.Appwright.svg -t %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/
%files
%license LICENSE
%{python3_sitelib}/appwright*
%{_bindir}/appwright
%{_datadir}/applications/*.desktop
%{_metainfodir}/*.xml
%{_datadir}/icons/hicolor/scalable/apps/*.svg
