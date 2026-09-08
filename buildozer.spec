[app]

title = RFID Tablet

package.name = rfidtablet
package.domain = org.example

source.dir = .

source.include_exts = py,png,jpg,kv,atlas,pem

version = 0.1

requirements = python3,kivy,pyjnius,android,certifi

orientation = landscape
fullscreen = 1

android.add_jars = libs/acssmc-1.1.8.jar

android.permissions = INTERNET

android.extra_manifest_xml = ./src/android/extra_manifest.xml

android.api = 33
android.minapi = 24

android.archs = arm64-v8a

p4a.branch = develop